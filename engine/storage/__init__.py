"""Local storage of private data: the storage key and the encrypted mapping store."""

# Here, not in mappings.py, so that the CLI can name them without importing the engine.
DEFAULT_DAYS = 30  # how long a saved mapping is kept, unless the user chooses otherwise
MAX_DAYS = 365
