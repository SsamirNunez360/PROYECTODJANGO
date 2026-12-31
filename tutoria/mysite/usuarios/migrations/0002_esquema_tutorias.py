import django.db.models.deletion
import django.utils.timezone
from django.db import migrations, models


def actualizar_esquema(apps, schema_editor):
    introspection = schema_editor.connection.introspection
    with schema_editor.connection.cursor() as cursor:
        tablas = {tabla.casefold(): tabla for tabla in introspection.table_names(cursor)}

    # Adoptar las tablas que ya existen en MariaDB y crear las que falten.
    for nombre in ('UsuarioPersonalizado', 'Estudiante', 'Tutor', 'Solicitud', 'Sesion'):
        modelo = apps.get_model('usuarios', nombre)
        tabla = modelo._meta.db_table
        if tabla.casefold() not in tablas:
            schema_editor.create_model(modelo)
            continue

        with schema_editor.connection.cursor() as cursor:
            columnas = {
                col.name.casefold()
                for col in introspection.get_table_description(cursor, tablas[tabla.casefold()])
            }

        if nombre == 'UsuarioPersonalizado' and 'password' not in columnas and 'contrasenia' in columnas:
            tabla_sql = schema_editor.quote_name(tabla)
            schema_editor.execute(
                f'ALTER TABLE {tabla_sql} RENAME COLUMN contrasenia TO password'
            )
            columnas.add('password')

        campos_nuevos = {
            'UsuarioPersonalizado': ('date_joined',),
            'Estudiante': ('id_usuario_json',),
            'Tutor': ('id_tutor_json', 'disponibilidad', 'calificacion_promedio'),
            'Sesion': ('comentarios',),
        }
        for campo in campos_nuevos.get(nombre, ()):
            field = modelo._meta.get_field(campo)
            if field.column.casefold() not in columnas:
                schema_editor.add_field(modelo, field)
                columnas.add(field.column.casefold())

        faltantes = {field.column for field in modelo._meta.local_fields if field.column.casefold() not in columnas}
        if faltantes:
            raise RuntimeError(f'Faltan columnas en {tabla}: {", ".join(sorted(faltantes))}')


def crear_perfiles_faltantes(apps, schema_editor):
    alias = schema_editor.connection.alias
    Usuario = apps.get_model('usuarios', 'UsuarioPersonalizado')
    for tipo, nombre, campo, prefijo in (
        ('Estudiante', 'Estudiante', 'id_usuario_json', 'E'),
        ('Tutor', 'Tutor', 'id_tutor_json', 'T'),
    ):
        perfiles = apps.get_model('usuarios', nombre).objects.using(alias)
        usuarios = Usuario.objects.using(alias).filter(tipo__iexact=tipo).exclude(
            pk__in=perfiles.exclude(usuario_id__isnull=True).values('usuario_id')
        )
        for usuario_id in usuarios.values_list('pk', flat=True).iterator():
            perfiles.get_or_create(usuario_id=usuario_id, defaults={campo: f'{prefijo}-U{usuario_id}'})


class Migration(migrations.Migration):
    atomic = False
    dependencies = [('usuarios', '0001_initial')]

    estado = [
        migrations.DeleteModel(name='UsuarioPersonalizado'),
        migrations.CreateModel(
            name='UsuarioPersonalizado',
            fields=[
                ('idUsuario', models.AutoField(db_column='idUsuario', primary_key=True, serialize=False)),
                ('correo', models.EmailField(max_length=100, unique=True)),
                ('password', models.CharField(db_column='password', max_length=128)),
                ('nombre', models.CharField(max_length=100)),
                ('apellido', models.CharField(max_length=100)),
                ('tipo', models.CharField(max_length=100)),
                ('is_superuser_db', models.CharField(db_column='is_superuser', default='0', max_length=100)),
                ('is_staff_db', models.CharField(db_column='is_staff', default='0', max_length=100)),
                ('is_active_db', models.CharField(db_column='is_active', default='1', max_length=100)),
                ('last_login', models.DateTimeField(blank=True, null=True, verbose_name='last login')),
                ('date_joined', models.DateTimeField(blank=True, default=django.utils.timezone.now, null=True)),
            ],
            options={
                'db_table': 'tbl_Usuarios',
            },
        ),
        migrations.CreateModel(
            name='Estudiante',
            fields=[
                ('idEstudiante', models.AutoField(db_column='idEstudiante', primary_key=True, serialize=False)),
                ('id_usuario_json', models.CharField(blank=True, max_length=100, null=True)),
                ('nivel_academico', models.CharField(blank=True, default='', max_length=100)),
                ('materias_interes', models.TextField(default='[]')),
                ('usuario', models.OneToOneField(db_column='idUsuario', on_delete=django.db.models.deletion.CASCADE, to='usuarios.usuariopersonalizado')),
            ],
            options={
                'db_table': 'tbl_Estudiantes',
            },
        ),
        migrations.CreateModel(
            name='Solicitud',
            fields=[
                ('idSolicitud', models.AutoField(db_column='idSolicitud', primary_key=True, serialize=False)),
                ('id_solicitud_json', models.CharField(max_length=40, unique=True)),
                ('materia', models.CharField(max_length=100)),
                ('fecha_hora_preferida', models.DateTimeField(null=True)),
                ('estado', models.CharField(default='Pendiente', max_length=20)),
                ('fecha_creacion', models.DateTimeField(default=django.utils.timezone.now)),
                ('estudiante', models.ForeignKey(db_column='idEstudiante', on_delete=django.db.models.deletion.PROTECT, to='usuarios.estudiante')),
            ],
            options={
                'db_table': 'tbl_Solicitudes',
            },
        ),
        migrations.CreateModel(
            name='Tutor',
            fields=[
                ('idTutor', models.AutoField(db_column='idTutor', primary_key=True, serialize=False)),
                ('id_tutor_json', models.CharField(blank=True, max_length=100, null=True)),
                ('materias_especialidad', models.TextField(default='[]')),
                ('disponibilidad', models.TextField(default='{}')),
                ('calificacion_promedio', models.DecimalField(decimal_places=2, default=0, max_digits=3)),
                ('usuario', models.OneToOneField(db_column='idUsuario', on_delete=django.db.models.deletion.CASCADE, to='usuarios.usuariopersonalizado')),
            ],
            options={
                'db_table': 'tbl_Tutores',
            },
        ),
        migrations.CreateModel(
            name='Sesion',
            fields=[
                ('idSesion', models.AutoField(db_column='idSesion', primary_key=True, serialize=False)),
                ('id_sesion_json', models.CharField(max_length=40, unique=True)),
                ('materia', models.CharField(max_length=100)),
                ('fecha_hora', models.DateTimeField(null=True)),
                ('estado', models.CharField(default='Confirmada', max_length=20)),
                ('calificacion_dada', models.PositiveSmallIntegerField(blank=True, null=True)),
                ('comentarios', models.TextField(blank=True, null=True)),
                ('estudiante', models.ForeignKey(db_column='idEstudiante', null=True, on_delete=django.db.models.deletion.PROTECT, to='usuarios.estudiante')),
                ('tutor', models.ForeignKey(db_column='idTutor', null=True, on_delete=django.db.models.deletion.PROTECT, to='usuarios.tutor')),
            ],
            options={
                'db_table': 'tbl_Sesiones',
            },
        ),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(state_operations=estado),
        migrations.RunPython(actualizar_esquema),
        migrations.RunPython(crear_perfiles_faltantes, migrations.RunPython.noop, atomic=True),
    ]
