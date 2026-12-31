# TutorIA Connect Pro

Aplicación Django para registrar estudiantes y tutores, solicitar y asignar tutorías y consultar el historial.

## Desarrollo local

Con Python 3.12:

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
DJANGO_DEBUG=1 .venv/bin/python tutoria/mysite/manage.py migrate
DJANGO_DEBUG=1 .venv/bin/python tutoria/mysite/manage.py createsuperuser
./iniciar_servidor.sh
```

Abre [TutorIA Connect Pro](http://localhost:8000/). SQLite guarda los datos de desarrollo en `tutoria/mysite/local.sqlite3`. Puedes usar `DJANGO_SQLITE_PATH` para elegir otro archivo.

Estudiantes y tutores pueden crear sus cuentas desde la web. La administración se asigna con `createsuperuser`. Para que una solicitud se pueda asignar, un tutor debe tener la materia solicitada y agregar la fecha y hora como libre desde su perfil.

```sh
DJANGO_DEBUG=1 .venv/bin/python tutoria/mysite/manage.py check
DJANGO_DEBUG=1 .venv/bin/python tutoria/mysite/manage.py test usuarios
```

Consulta la [configuración para MariaDB o MySQL y la importación de datos](deploy/README_DEPLOY.md).
