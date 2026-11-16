def handle_reset(user, new_password, session_factory):
    user.set_password(new_password)
    return session_factory.create_authenticated_session(user)   # skips MFA step
