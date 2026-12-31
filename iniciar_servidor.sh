#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
export DJANGO_DEBUG="${DJANGO_DEBUG:-1}"
python_django="${DJANGO_PYTHON:-.venv/bin/python}"
exec "$python_django" tutoria/mysite/manage.py runserver "$@"
