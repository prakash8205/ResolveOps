def access_token_lifetime(config: dict) -> int:
    # config["session.lifetime"] = 480 (intended: minutes)
    return int(config["session.lifetime"])  # interpreted as SECONDS by the token library
