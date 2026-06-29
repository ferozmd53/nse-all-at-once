# nselocaldb/__init__.py - BEST VERSION
from . import symbols
from . import historical
from .historical import download_historical

# Import the symbols class directly
from .symbols import symbols

# Now you can import like this:
# from nselocaldb import symbols  (this will be the class, not the module)

__all__ = ['symbols', 'historical', 'download_historical']
