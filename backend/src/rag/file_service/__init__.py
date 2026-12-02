"""File service and files-slice BFF routes.

The package follows the Level 3 drawing ``step1_lvl3_v1_file-service.drawio``:
representation (``routes/``, ``events``, ``mappers``), business logic
(``business/``), and repositories (``repositories/``). One service handles the
files routes and the ``rag-file-reg`` registration consumer; the handler is
``rag.file_service.main.lambda_handler``.
"""
