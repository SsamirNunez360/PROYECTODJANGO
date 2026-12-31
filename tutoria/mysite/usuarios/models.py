from django.contrib.auth.models import AbstractBaseUser, BaseUserManager
from django.db import models
from django.utils import timezone


class MiUserManager(BaseUserManager):
    def get_by_natural_key(self, correo):
        try:
            return self.get(correo=correo)
        except self.model.DoesNotExist:
            try:
                return self.get(correo__iexact=correo)
            except self.model.MultipleObjectsReturned as error:
                raise self.model.DoesNotExist from error

    def create_user(self, correo, password=None, **extra_fields):
        if not correo:
            raise ValueError('El correo es obligatorio.')
        usuario = self.model(correo=self.normalize_email(correo.strip()).lower(), **extra_fields)
        usuario.set_password(password)
        usuario.save(using=self._db)
        return usuario

    def create_superuser(self, correo, password=None, **extra_fields):
        extra_fields.setdefault('tipo', 'Admin')
        extra_fields.setdefault('is_staff_db', '1')
        extra_fields.setdefault('is_superuser_db', '1')
        if not password or not all(
            str(extra_fields[field]) in ('1', 'True')
            for field in ('is_staff_db', 'is_superuser_db')
        ):
            raise ValueError('Un superusuario requiere contraseña y permisos de administración.')
        return self.create_user(correo, password, **extra_fields)


class UsuarioPersonalizado(AbstractBaseUser):
    idUsuario = models.AutoField(primary_key=True, db_column='idUsuario')
    correo = models.EmailField(unique=True, max_length=100)
    password = models.CharField(max_length=128, db_column='password')
    nombre = models.CharField(max_length=100)
    apellido = models.CharField(max_length=100)
    tipo = models.CharField(max_length=100)
    is_superuser_db = models.CharField(max_length=100, db_column='is_superuser', default='0')
    is_staff_db = models.CharField(max_length=100, db_column='is_staff', default='0')
    is_active_db = models.CharField(max_length=100, db_column='is_active', default='1')
    date_joined = models.DateTimeField(default=timezone.now, null=True, blank=True)

    USERNAME_FIELD = 'correo'
    REQUIRED_FIELDS = ['nombre', 'apellido']
    objects = MiUserManager()

    class Meta:
        db_table = 'tbl_Usuarios'

    def __str__(self):
        return f'{self.nombre} {self.apellido} ({self.correo})'

    @property
    def is_active(self):
        return str(self.is_active_db) in ('1', 'True')

    @property
    def is_staff(self):
        return str(self.is_staff_db) in ('1', 'True')

    @property
    def is_superuser(self):
        return str(self.is_superuser_db) in ('1', 'True')

    def has_perm(self, perm, obj=None):
        return self.is_active and self.is_superuser

    def has_module_perms(self, app_label):
        return self.is_active and self.is_superuser


class Estudiante(models.Model):
    idEstudiante = models.AutoField(primary_key=True, db_column='idEstudiante')
    usuario = models.OneToOneField(UsuarioPersonalizado, on_delete=models.CASCADE, db_column='idUsuario')
    id_usuario_json = models.CharField(max_length=100, null=True, blank=True)
    nivel_academico = models.CharField(max_length=100, blank=True, default='')
    materias_interes = models.TextField(default='[]')

    class Meta:
        db_table = 'tbl_Estudiantes'

    @property
    def codigo(self):
        return self.id_usuario_json or f'E{self.pk:03d}'


class Tutor(models.Model):
    idTutor = models.AutoField(primary_key=True, db_column='idTutor')
    usuario = models.OneToOneField(UsuarioPersonalizado, on_delete=models.CASCADE, db_column='idUsuario')
    id_tutor_json = models.CharField(max_length=100, null=True, blank=True)
    materias_especialidad = models.TextField(default='[]')
    disponibilidad = models.TextField(default='{}')
    calificacion_promedio = models.DecimalField(max_digits=3, decimal_places=2, default=0)

    class Meta:
        db_table = 'tbl_Tutores'

    @property
    def codigo(self):
        return self.id_tutor_json or f'T{self.pk:03d}'


class Solicitud(models.Model):
    idSolicitud = models.AutoField(primary_key=True, db_column='idSolicitud')
    id_solicitud_json = models.CharField(max_length=40, unique=True)
    estudiante = models.ForeignKey(Estudiante, on_delete=models.PROTECT, db_column='idEstudiante')
    materia = models.CharField(max_length=100)
    fecha_hora_preferida = models.DateTimeField(null=True)
    estado = models.CharField(max_length=20, default='Pendiente')
    fecha_creacion = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = 'tbl_Solicitudes'


class Sesion(models.Model):
    idSesion = models.AutoField(primary_key=True, db_column='idSesion')
    id_sesion_json = models.CharField(max_length=40, unique=True)
    estudiante = models.ForeignKey(Estudiante, on_delete=models.PROTECT, db_column='idEstudiante', null=True)
    tutor = models.ForeignKey(Tutor, on_delete=models.PROTECT, db_column='idTutor', null=True)
    materia = models.CharField(max_length=100)
    fecha_hora = models.DateTimeField(null=True)
    estado = models.CharField(max_length=20, default='Confirmada')
    calificacion_dada = models.PositiveSmallIntegerField(null=True, blank=True)
    comentarios = models.TextField(null=True, blank=True)

    class Meta:
        db_table = 'tbl_Sesiones'
