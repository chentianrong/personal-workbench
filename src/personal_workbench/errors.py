class WorkbenchError(Exception):
    def __init__(self, code: str, message: str, status: int = 500, **details: object):
        super().__init__(message)
        self.code = code
        self.status = status
        self.details = details


class ValidationError(WorkbenchError):
    def __init__(self, code: str, message: str, **details: object):
        super().__init__(code, message, 422, **details)


class NotFoundError(WorkbenchError):
    def __init__(self):
        super().__init__("not_found", "Record not found.", 404)


class ConflictError(WorkbenchError):
    def __init__(self, code: str, message: str, **details: object):
        super().__init__(code, message, 409, **details)


class RevisionConflict(WorkbenchError):
    def __init__(self, current_revision: int):
        super().__init__("revision_conflict", "The record has changed.", 412,
                         current_revision=current_revision)


class StorageBusy(WorkbenchError):
    def __init__(self):
        super().__init__("storage_busy", "Workspace is busy. Try again.", 503)


class UploadTooLarge(WorkbenchError):
    def __init__(self):
        super().__init__("upload_too_large", "File exceeds the permitted size.", 413)
