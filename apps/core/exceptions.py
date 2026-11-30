class BusinessRuleError(Exception):
    """Raised by service functions when a business rule blocks an action.

    Views catch it and show the message to the user; the API (week 3) maps it to 409/400.
    """
