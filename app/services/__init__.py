"""Business logic, independent of FastAPI (#302).

Services validate input, call the repositories in app/database, and own the
transaction: each public function that writes commits once and raises
app.exceptions errors, which the global handler maps to HTTP responses.
"""
