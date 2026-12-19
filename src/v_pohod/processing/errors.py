class ProcessingError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class ElevationUnavailable(ProcessingError):
    def __init__(self):
        super().__init__("ELEVATION_PROVIDER_UNAVAILABLE", "Источник высот временно недоступен.")
