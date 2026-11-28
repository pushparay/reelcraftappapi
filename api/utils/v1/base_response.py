"""Standard response envelope: {response_message, response_data, meta}."""


def build_envelope(message="Success", data=None, meta=None):
    return {
        "response_message": message,
        "response_data": data if data is not None else {},
        "meta": meta or {},
    }


def build_error_envelope(message, error_code, details=None):
    meta = {"error_code": error_code}
    if details:
        meta["details"] = details
    return build_envelope(message=message, data={}, meta=meta)
