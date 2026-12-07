"""Classify provider failures without persisting their potentially private text."""
import re


class ContextLimitError(Exception):
    status_code = 400


def is_context_error(value):
    if isinstance(value, BaseException):
        if type(value).__name__ in ('ContextWindowExceededError', 'ContextLimitError'):
            return True
        value = str(value) + ' ' + str(getattr(value, 'body', ''))
    text = str(value).lower()
    return bool(re.search(r'context_length_exceeded|context_window_exceeded|prompt_too_long|'
                          r'maximum context length|prompt is too long|input is too long|'
                          r'exceeds? (?:the )?(?:model.s? )?(?:context window|context length)', text))
