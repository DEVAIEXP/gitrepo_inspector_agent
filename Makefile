check_dirs := src

check:
	ruff check $(check_dirs)
	ruff format --check $(check_dirs)

format:
	ruff check $(check_dirs) --fix
	ruff format $(check_dirs)
	
