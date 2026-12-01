"""Parse HTTP origin-form paths without treating //version as a host name."""
from urllib.parse import urlsplit

def split_target(target):
    # Player APIs can use //v2/... . Normalize only for route matching.
    # The original wire request and its query remain unchanged.
    if isinstance(target,str) and target.startswith('//'):
        target='/'+target.lstrip('/')
    return urlsplit(target)
