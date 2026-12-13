import json

def log_event(stream, event):
    stream.write(str(event))
