from tracewise_core import ClientConfig


def create_client(endpoint: str) -> ClientConfig:
    return ClientConfig(endpoint=endpoint)
