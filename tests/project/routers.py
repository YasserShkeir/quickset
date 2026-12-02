class Nothing:
    """A database router that decides nothing. Its presence is what a test needs."""

    def db_for_read(self, model, **hints):
        return None
