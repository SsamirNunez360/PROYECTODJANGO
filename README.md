# TutorIA Connect Pro

Aplicación Django para registrar estudiantes y tutores, solicitar y asignar tutorías y consultar el historial.

## Desarrollo local

Usa Python 3.12 y crea una base de desarrollo en MariaDB o MySQL. Configura `DJANGO_DB_NAME`, `DJANGO_DB_USER` y `DJANGO_DB_PASSWORD` en tu entorno antes de iniciar Django. Si el servidor usa otro host o puerto, configura `DJANGO_DB_HOST` y `DJANGO_DB_PORT`.

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
DJANGO_DEBUG=1 .venv/bin/python tutoria/mysite/manage.py migrate
DJANGO_DEBUG=1 .venv/bin/python tutoria/mysite/manage.py createsuperuser
./iniciar_servidor.sh
```

Abre [TutorIA Connect Pro](http://localhost:8000/).

Estudiantes y tutores pueden crear sus cuentas desde la web. La administración se asigna con `createsuperuser`. Para asignar una solicitud, el tutor debe tener una cuenta activa, enseñar la materia y tener disponible el horario. Cuando hay varios tutores disponibles, la asignación da prioridad al promedio de las sesiones completadas y usa la calificación inicial si todavía no hay evaluaciones.

Las pruebas crean una base separada con el prefijo `test_`. Usa una cuenta de desarrollo con permisos para crearla y eliminarla.

```sh
DJANGO_DEBUG=1 .venv/bin/python tutoria/mysite/manage.py check
DJANGO_DEBUG=1 .venv/bin/python tutoria/mysite/manage.py test usuarios
```

Consulta la [configuración para MariaDB o MySQL y la importación de datos](deploy/README_DEPLOY.md).
