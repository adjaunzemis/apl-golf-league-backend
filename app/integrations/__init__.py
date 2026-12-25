"""Clients for outside services (#505).

Services receive a client as an argument, the way they call repositories, so
tests can pass a fake. Like services, these never import FastAPI.
"""
