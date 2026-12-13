from auth.constants import SECRET

def format_token(user):
    return f"{user}:{SECRET}"

def parse_token(token):
    user, secret = token.split(":", 1)
    return {"user": user, "secret": secret}

def verify(token):
    # Bug: checks wrong separator / field.
    user, _, rest = token.partition("|")
    return rest == SECRET
