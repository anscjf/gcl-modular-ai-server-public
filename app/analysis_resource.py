"""One in-process FEM allocation shared by public spatial/template endpoints.

Run the constrained host with one API process. Multiple worker processes each
have their own semaphore; this is not a distributed resource lock.
"""
from threading import BoundedSemaphore

FEM_GATE=BoundedSemaphore(1)
