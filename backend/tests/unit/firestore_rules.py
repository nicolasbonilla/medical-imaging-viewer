"""What the metadata store refuses, for the in-memory stand-ins of the tests (PRB-041).

Firestore (Standard edition) does not store a list directly inside a list ("An array can't contain another array value as
one of its elements", Supported data types): the write fails with InvalidArgument (400). It has no conversion for other
types either: the client raises TypeError. Stand-ins that accept everything let the region classification pass every
test from PRB-003 on while the published store refused it.
"""
from datetime import datetime


def refuse_what_firestore_refuses(data, path="") -> None:
    """Raises what the real client or service would raise for `data`; returns None when it can be stored."""
    if isinstance(data, dict):
        for key, value in data.items():
            refuse_what_firestore_refuses(value, f"{path}.{key}" if path else str(key))
    elif isinstance(data, (list, tuple)):
        for i, value in enumerate(data):
            if isinstance(value, (list, tuple)):
                from google.api_core.exceptions import InvalidArgument
                raise InvalidArgument(f"Property {path} contains an invalid nested entity.")
            refuse_what_firestore_refuses(value, f"{path}[{i}]")
    elif data is not None and not isinstance(data, (bool, int, float, str, bytes, datetime)):
        raise TypeError(f"Cannot convert to a Firestore Value: {path} ({type(data).__name__})")
