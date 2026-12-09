# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Errors of the job service."""

from __future__ import annotations


class JobError(RuntimeError):
    """A job cannot be started, found, or asked to do what was requested."""


class UnknownJob(JobError):
    """No job of that id in this session or the journal."""


class JobNotSucceeded(JobError):
    """A result was requested of a job that has not succeeded."""


class RecordError(JobError):
    """A job's journal row fails a read rule of the job contract."""


class JobUnverifiable(JobError):
    """An unfinished job journaled on another host, or whose owner can't be checked from here. It answers neither
    running nor interrupted, and its row stays as written (spec 004 FR-016)."""

    code = "jobs.unverifiable"


class JobResultTooLarge(JobError):
    """A result file over the fixed result cap (``RESULT_MAX_BYTES``), refused before it is read."""

    code = "jobs.result_too_large"
