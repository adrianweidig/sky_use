"""Adapt local structured choices to the same decision connection as visual questions."""
from .connection import require_input
from .motion_advisor import MotionAdvisor
from .text_choice import choose


def motion_advisor(settings):
    endpoint=require_input(settings,"motion_facts")
    return MotionAdvisor(endpoint.model,lambda context,question,options:
                         choose(endpoint,context,question,options))
