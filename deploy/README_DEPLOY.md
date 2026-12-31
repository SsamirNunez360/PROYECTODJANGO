# Configuración con MariaDB o MySQL

Instala las dependencias de `requirements.txt` en el entorno virtual. El paquete `mysqlclient` requiere las bibliotecas de desarrollo del cliente y `pkg-config` si debe compilarse.

Configura estas variables en el entorno del proceso Django y de los comandos de gestión:

| Variable | Valor |
| --- | --- |
| `DJANGO_SECRET_KEY` | Clave nueva y exclusiva de la instalación |
| `DJANGO_ALLOWED_HOSTS` | Dominios autorizados separados por comas |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | Orígenes HTTPS separados por comas si la topología los requiere |
| `DJANGO_DB_NAME`, `DJANGO_DB_USER`, `DJANGO_DB_PASSWORD` | Datos de conexión a la base existente o nueva |
| `DJANGO_DB_HOST`, `DJANGO_DB_PORT` | Servidor y puerto, con valores predeterminados `localhost` y `3306`. Para un socket Unix, usa su ruta absoluta en `DJANGO_DB_HOST`. |
| `DJANGO_DB_TIME_ZONE` | Usa `America/Tegucigalpa` si los campos de fecha existentes contienen horas locales. Omítela si contienen UTC o la base está vacía. |

En producción, la configuración predeterminada requiere HTTPS y configura las cookies de sesión y CSRF para HTTPS. Si el TLS termina en un proxy, conserva la indicación HTTPS mediante la configuración de tu servidor WSGI.

## Migración

1. Crea un respaldo de la base y prueba el cambio sobre una copia.
2. Ejecuta `python tutoria/mysite/manage.py migrate --fake-initial`. Django reconoce la tabla original si ya existía. La migración siguiente conserva las tablas existentes, adapta las columnas de la aplicación y crea los perfiles faltantes.
3. Ejecuta `python tutoria/mysite/manage.py collectstatic --noinput` y `python tutoria/mysite/manage.py check --deploy`.
4. Crea un superusuario con `python tutoria/mysite/manage.py createsuperuser` si aún no hay cuentas administrativas autorizadas.

## Importación local de JSON

Para incorporar datos de la consola o de una instalación anterior, guarda los archivos `estudiantes.json`, `tutores.json`, `sesiones.json` y `solicitudes.json` en una carpeta local y ejecuta:

```sh
python tutoria/mysite/manage.py cargar_usuarios_desde_json --directorio /ruta/a/datos
```

La importación reutiliza las cuentas existentes y conserva su contraseña. Si algún registro hace referencia a un perfil ausente, el comando informa de su posición en el archivo y continúa con los demás. Las cuentas nuevas importadas carecen de contraseña activa. Asígnales una mediante `manage.py changepassword <correo>` para habilitar su acceso. Los archivos de datos que antes estaban en Git se conservan en las copias anteriores del repositorio.
