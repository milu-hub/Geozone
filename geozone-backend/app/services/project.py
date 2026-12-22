"""地图项目服务：项目 CRUD、发布版本与回滚（接口 4.1~4.8，详细设计 5.8）。"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app.core.exceptions import Forbidden, NotFound
from app.models.enums import (
    EditAction,
    PermissionLevel,
    ProjectStatus,
    VersionSource,
)
from app.models.governance import EditLog, MapVersion, ObjectVersion
from app.models.map import MapProject, MapTemplate
from app.models.user import User
from app.repositories.object import ObjectRepository
from app.repositories.object_type import ObjectTypeRepository
from app.repositories.permission import PermissionRepository
from app.repositories.project import MapVersionRepository, ProjectRepository
from app.repositories.versioning import EditLogRepository, ObjectVersionRepository
from app.repositories.workspace import WorkspaceRepository
from app.schemas.common import Page
from app.schemas.project import (
    ProjectCreateRequest,
    ProjectDetailOut,
    ProjectOut,
    ProjectStats,
    ProjectUpdateRequest,
    ProjectVersionCreateRequest,
    ProjectVersionOut,
    RestoreConflict,
    RestoreResult,
)
from app.services.object_snapshot import apply_snapshot
from app.services.permission import PermissionService
from app.services.professional import (
    PROFESSIONAL_MODELS,
    restore_professional_snapshot,
)
from app.services.template import apply_template


def _project_out(project: MapProject, role: str, object_count: int) -> ProjectOut:
    return ProjectOut(
        id=project.id,
        workspace_id=project.workspace_id,
        name=project.name,
        description=project.description or "",
        status=project.status,
        role=role,
        object_count=object_count,
        created_by=project.created_by,
        created_at=project.created_at,
        updated_at=project.updated_at,
    )


def _version_out(version: MapVersion) -> ProjectVersionOut:
    return ProjectVersionOut(
        id=version.id,
        project_id=version.project_id,
        version_no=version.version_no,
        source=version.source,
        description=version.description,
        created_by=version.created_by,
        created_at=version.created_at,
    )


class ProjectService:
    @staticmethod
    def list_projects(
        db: Session,
        user: User,
        *,
        workspace_id: uuid.UUID | None,
        q: str | None,
        mine: bool,
        page: int,
        page_size: int,
    ) -> Page[ProjectOut]:
        workspace_roles = PermissionService.user_workspace_roles(db, user.id)

        if workspace_id is not None:
            workspace = WorkspaceRepository.get(db, workspace_id)
            if workspace is None:
                raise NotFound("工作空间不存在")
            if workspace_id not in workspace_roles:
                raise Forbidden("无权访问该空间")
            workspace_ids = [workspace_id]
            acl_project_ids: list[uuid.UUID] = []
        else:
            workspace_ids = list(workspace_roles)
            acl_project_ids = PermissionRepository.project_ids_shared_with_user(
                db, user.id, workspace_ids
            )

        projects, total = ProjectRepository.list_accessible(
            db,
            workspace_ids=workspace_ids,
            acl_project_ids=acl_project_ids,
            q=q,
            mine_user_id=user.id if mine else None,
            page=page,
            page_size=page_size,
        )
        roles = PermissionService.project_roles(
            db, projects, user.id, workspace_roles=workspace_roles
        )
        counts = ProjectRepository.count_objects_by_project(db, [p.id for p in projects])

        items: list[ProjectOut] = []
        for project in projects:
            role = roles.get(project.id)
            if role is None:
                continue
            items.append(_project_out(project, role, counts.get(project.id, 0)))
        return Page(items=items, page=page, page_size=page_size, total=total)

    @staticmethod
    def create_project(
        db: Session, user: User, payload: ProjectCreateRequest
    ) -> ProjectOut:
        workspace = PermissionService.require_workspace(
            db, payload.workspace_id, user.id, PermissionLevel.EDIT.value
        )

        template: MapTemplate | None = None
        if payload.template_id is not None:
            template = db.get(MapTemplate, payload.template_id)
            if template is None:
                raise NotFound("模板不存在")
            if template.workspace_id is not None and template.workspace_id != workspace.id:
                template_ws = WorkspaceRepository.get(db, template.workspace_id)
                if template_ws is None or WorkspaceRepository.role_of(
                    db, template_ws, user.id
                ) is None:
                    raise NotFound("模板不存在")

        project = MapProject(
            workspace_id=workspace.id,
            name=payload.name,
            description=payload.description,
            status=ProjectStatus.ACTIVE.value,
            created_by=user.id,
        )
        try:
            ProjectRepository.add(db, project)
            db.flush()
            if template is not None:
                apply_template(db, project, template.payload)
            db.commit()
        except Exception:
            db.rollback()
            raise
        return _project_out(project, "owner", 0)

    @staticmethod
    def _get_project(db: Session, project_id: uuid.UUID) -> MapProject:
        project = ProjectRepository.get(db, project_id)
        if project is None:
            raise NotFound("项目不存在")
        return project

    @staticmethod
    def get_project(db: Session, user: User, project_id: uuid.UUID) -> ProjectDetailOut:
        project = ProjectService._get_project(db, project_id)
        role = PermissionService.require_project(
            db, project, user, PermissionLevel.VIEW.value
        )
        objects = ProjectRepository.object_count(db, project.id)
        stats = ProjectStats(
            regions=ProjectRepository.region_count(db, project.id),
            objects=objects,
            floors=ProjectRepository.floor_count(db, project.id),
        )
        base = _project_out(project, role, objects)
        return ProjectDetailOut(**base.model_dump(), stats=stats)

    @staticmethod
    def update_project(
        db: Session, user: User, project_id: uuid.UUID, payload: ProjectUpdateRequest
    ) -> ProjectOut:
        project = ProjectService._get_project(db, project_id)
        role = PermissionService.require_project(
            db, project, user, PermissionLevel.MANAGE.value
        )
        if payload.name is not None:
            project.name = payload.name
        if "description" in payload.model_fields_set:
            project.description = payload.description
        if payload.status is not None:
            project.status = payload.status
        db.commit()
        db.refresh(project)
        return _project_out(project, role, ProjectRepository.object_count(db, project.id))

    @staticmethod
    def delete_project(db: Session, user: User, project_id: uuid.UUID) -> None:
        project = ProjectService._get_project(db, project_id)
        PermissionService.require_project(db, project, user, PermissionLevel.MANAGE.value)
        project.deleted_at = datetime.now(UTC)
        db.commit()

    # ---- 发布版本（详细设计 5.8）----

    @staticmethod
    def create_version(
        db: Session,
        user: User,
        project_id: uuid.UUID,
        payload: ProjectVersionCreateRequest,
    ) -> ProjectVersionOut:
        project = ProjectService._get_project(db, project_id)
        PermissionService.require_project(db, project, user, PermissionLevel.MANAGE.value)

        # 锁项目行，串行化 version_no 生成，避免并发发布撞唯一约束
        locked = ProjectRepository.get(db, project_id, for_update=True)
        if locked is None:
            raise NotFound("项目不存在")
        version_no = MapVersionRepository.max_version_no(db, project_id) + 1
        manifest = {"objects": ObjectRepository.published_manifest(db, project_id)}
        version = MapVersion(
            project_id=project_id,
            version_no=version_no,
            source=VersionSource.PUBLISH.value,
            description=payload.description,
            manifest=manifest,
            created_by=user.id,
        )
        MapVersionRepository.add(db, version)
        db.commit()
        return _version_out(version)

    @staticmethod
    def list_versions(
        db: Session,
        user: User,
        project_id: uuid.UUID,
        page: int,
        page_size: int,
    ) -> Page[ProjectVersionOut]:
        project = ProjectService._get_project(db, project_id)
        PermissionService.require_project(db, project, user, PermissionLevel.VIEW.value)
        versions, total = MapVersionRepository.list_for_project(
            db, project_id, page=page, page_size=page_size
        )
        return Page(
            items=[_version_out(v) for v in versions],
            page=page,
            page_size=page_size,
            total=total,
        )

    @staticmethod
    def restore_version(
        db: Session, user: User, project_id: uuid.UUID, version_no: int
    ) -> RestoreResult:
        """回滚到指定发布版本：逐个对象按 manifest 目标版本重放 object_versions 快照。

        每次恢复产生新版本（当前版本 +1）并写 object_versions / edit_logs(action=rollback)；
        缺失对象、快照缺失或快照非法进入 conflicts，不影响其余对象恢复。
        """
        project = ProjectService._get_project(db, project_id)
        PermissionService.require_project(db, project, user, PermissionLevel.MANAGE.value)
        version = MapVersionRepository.get_by_version(db, project_id, version_no)
        if version is None:
            raise NotFound("版本不存在")

        manifest = version.manifest if isinstance(version.manifest, dict) else {}
        entries = manifest.get("objects")
        if not isinstance(entries, dict):
            entries = {}

        restored = 0
        conflicts: list[RestoreConflict] = []
        for raw_object_id, raw_target_version in entries.items():
            try:
                object_id = uuid.UUID(str(raw_object_id))
                target_version = int(raw_target_version)
            except (TypeError, ValueError):
                conflicts.append(
                    RestoreConflict(
                        object_id=str(raw_object_id), reason="invalid_manifest_entry"
                    )
                )
                continue

            obj = ObjectRepository.get_in_project(
                db, project_id, object_id, for_update=True
            )
            if obj is None:
                conflicts.append(
                    RestoreConflict(
                        object_id=str(object_id),
                        target_version=target_version,
                        reason="object_not_found",
                    )
                )
                continue

            current_version = obj.version
            if current_version == target_version:
                continue
            if current_version < target_version:
                conflicts.append(
                    RestoreConflict(
                        object_id=str(object_id),
                        target_version=target_version,
                        current_version=current_version,
                        reason="version_unavailable",
                    )
                )
                continue

            snapshot = ObjectVersionRepository.get(db, object_id, target_version)
            if snapshot is None:
                conflicts.append(
                    RestoreConflict(
                        object_id=str(object_id),
                        target_version=target_version,
                        current_version=current_version,
                        reason="snapshot_not_found",
                    )
                )
                continue
            try:
                with db.begin_nested():
                    apply_snapshot(obj, snapshot.data)
                    object_type = ObjectTypeRepository.get(
                        db, obj.object_type_id, include_deleted=True
                    )
                    code = (
                        object_type.code
                        if object_type is not None
                        and object_type.code in PROFESSIONAL_MODELS
                        else None
                    )
                    if isinstance(snapshot.data, dict) and "professional" in snapshot.data:
                        restore_professional_snapshot(
                            db, obj, code, snapshot.data.get("professional")
                        )
                    new_version = current_version + 1
                    obj.version = new_version
                    data = snapshot.data if isinstance(snapshot.data, dict) else {}
                    ObjectVersionRepository.add(
                        db,
                        ObjectVersion(
                            object_id=object_id,
                            version=new_version,
                            data=data,
                            created_by=user.id,
                        ),
                    )
                    EditLogRepository.add(
                        db,
                        EditLog(
                            object_id=object_id,
                            user_id=user.id,
                            action=EditAction.ROLLBACK.value,
                            old_version=current_version,
                            new_version=new_version,
                            summary={
                                "target_version": target_version,
                                "map_version_no": version_no,
                            },
                        ),
                    )
            except ValueError:
                db.expire(obj)
                conflicts.append(
                    RestoreConflict(
                        object_id=str(object_id),
                        target_version=target_version,
                        current_version=current_version,
                        reason="invalid_snapshot",
                    )
                )
                continue

            restored += 1

        db.commit()
        return RestoreResult(restored_objects=restored, conflicts=conflicts)
