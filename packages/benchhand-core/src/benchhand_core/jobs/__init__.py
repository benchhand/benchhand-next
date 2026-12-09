# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The job service: long jobs as supervised process groups, held in memory and journaled, with progress and
cancellation."""

from benchhand_contracts.models.jobs.job_schema import JobHandle

from benchhand_core.jobs.checkpoints import (
    Checkpoints,
    CheckpointScope,
    CheckpointStore,
    MemoryCheckpointStore,
)
from benchhand_core.jobs.errors import JobError, JobNotSucceeded, JobUnverifiable, RecordError, UnknownJob
from benchhand_core.jobs.identity import Unsupported, process_identity
from benchhand_core.jobs.service import (
    JobService,
    JobSpec,
    JobStart,
    LegacyRunFolder,
    StartReport,
    WorkSpec,
)
from benchhand_core.jobs.staging import StagingState, UnjudgedStaging, staging_state
from benchhand_core.jobs.work import JobWork, WorkLaunch, WorkLauncher

__all__ = [
    "CheckpointScope",
    "CheckpointStore",
    "Checkpoints",
    "JobError",
    "JobHandle",
    "JobNotSucceeded",
    "JobService",
    "JobSpec",
    "JobStart",
    "JobUnverifiable",
    "JobWork",
    "LegacyRunFolder",
    "MemoryCheckpointStore",
    "RecordError",
    "StagingState",
    "StartReport",
    "UnjudgedStaging",
    "UnknownJob",
    "Unsupported",
    "WorkLaunch",
    "WorkLauncher",
    "WorkSpec",
    "process_identity",
    "staging_state",
]
