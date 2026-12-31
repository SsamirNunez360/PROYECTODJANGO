import json
from decimal import Decimal, InvalidOperation
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.core.validators import validate_email
from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from mysite.tutorias import horarios, lista_materias
from usuarios.models import Estudiante, Sesion, Solicitud, Tutor, UsuarioPersonalizado


class Command(BaseCommand):
    help = 'Importa perfiles y tutorías desde archivos JSON locales.'

    def add_arguments(self, parser):
        parser.add_argument('--directorio', type=Path, default=settings.BASE_DIR / 'mysite' / 'data')
        parser.add_argument('--archivo', type=Path)

    def leer(self, archivo):
        try:
            datos = json.loads(archivo.read_text(encoding='utf-8'))
        except (OSError, ValueError) as error:
            raise CommandError(f'No se pudo leer {archivo.name}: {error}') from error
        if not isinstance(datos, list) or any(not isinstance(fila, dict) for fila in datos):
            raise CommandError(f'{archivo.name} debe contener una lista de registros.')
        return datos

    def fecha(self, valor):
        fecha = parse_datetime(valor) if isinstance(valor, str) else None
        if not fecha:
            raise ValueError('fecha inválida')
        if timezone.is_naive(fecha):
            return timezone.make_aware(fecha)
        return fecha

    def perfil(self, fila, tipo):
        correo = str(fila['email']).strip()
        validate_email(correo)
        if len(correo) > 100:
            raise ValueError('correo demasiado largo')
        nombre = str(fila['nombre']).split(maxsplit=1)
        if not nombre:
            raise ValueError('nombre vacío')
        cuenta = UsuarioPersonalizado.objects.filter(correo__iexact=correo).first()
        if cuenta is None:
            cuenta = UsuarioPersonalizado.objects.create_user(
                correo, nombre=nombre[0][:100], apellido=nombre[1][:100] if len(nombre) > 1 else '',
                tipo=tipo,
            )
        if cuenta.tipo != tipo:
            raise ValueError('el correo pertenece a una cuenta con otro tipo de usuario')
        codigo = str(fila['id_usuario'])
        if tipo == 'Estudiante':
            perfil, creado = Estudiante.objects.get_or_create(usuario=cuenta, defaults={
                'id_usuario_json': codigo, 'nivel_academico': str(fila.get('nivel_academico', ''))[:100],
                'materias_interes': json.dumps(lista_materias(fila.get('materias_interes'))),
            })
            if not creado and (not perfil.id_usuario_json or perfil.id_usuario_json == f'E-U{cuenta.pk}'):
                perfil.id_usuario_json = codigo
                perfil.save(update_fields=['id_usuario_json'])
        else:
            disponibilidad = horarios(json.dumps(fila.get('disponibilidad', {})))
            promedio = Decimal(str(fila.get('calificacion_promedio') or 0))
            if not promedio.is_finite() or not 0 <= promedio <= 5:
                raise ValueError('calificación promedio inválida')
            perfil, creado = Tutor.objects.get_or_create(usuario=cuenta, defaults={
                'id_tutor_json': codigo, 'disponibilidad': json.dumps(disponibilidad),
                'materias_especialidad': json.dumps(lista_materias(fila.get('materias_especialidad'))),
                'calificacion_promedio': promedio,
            })
            if not creado:
                cambios = []
                if not perfil.id_tutor_json or perfil.id_tutor_json == f'T-U{cuenta.pk}':
                    perfil.id_tutor_json = codigo
                    cambios.append('id_tutor_json')
                if disponibilidad and not horarios(perfil.disponibilidad):
                    perfil.disponibilidad = json.dumps(disponibilidad)
                    cambios.append('disponibilidad')
                if cambios:
                    perfil.save(update_fields=cambios)

    def tutoria(self, fila, archivo):
        estudiante = Estudiante.objects.get(id_usuario_json=fila['id_estudiante'])
        materia = str(fila['materia']).strip()
        if not materia or len(materia) > 100:
            raise ValueError('materia inválida')
        if archivo == 'sesiones':
            tutor = Tutor.objects.get(id_tutor_json=fila['id_tutor'])
            fecha = self.fecha(fila['fecha_hora'])
            calificacion = fila.get('calificacion_dada')
            if calificacion and not 1 <= int(calificacion) <= 5:
                raise ValueError('calificación inválida')
            codigo = str(fila['id_sesion'])
            # Los códigos del JSON no son globales cuando se importan distintos archivos.
            anterior = Sesion.objects.filter(id_sesion_json=codigo).first()
            if anterior and anterior.estudiante_id == estudiante.pk and anterior.tutor_id == tutor.pk and anterior.fecha_hora == fecha:
                return
            if anterior:
                codigo = uuid5(NAMESPACE_URL, f'{codigo}:{estudiante.pk}:{tutor.pk}:{fecha.isoformat()}').hex
            Sesion.objects.get_or_create(id_sesion_json=codigo, defaults={
                'estudiante': estudiante, 'tutor': tutor, 'materia': materia, 'fecha_hora': fecha,
                'estado': fila.get('estado') or 'Confirmada', 'calificacion_dada': int(calificacion) if calificacion else None,
                'comentarios': fila.get('comentarios'),
            })
        else:
            fecha = self.fecha(fila['fecha_hora_preferida'])
            if Solicitud.objects.filter(estudiante=estudiante, materia=materia, fecha_hora_preferida=fecha).exists():
                return
            if Sesion.objects.filter(estudiante=estudiante, materia=materia, fecha_hora=fecha).exists():
                return
            codigo = uuid5(NAMESPACE_URL, f'solicitud:{estudiante.pk}:{materia}:{fecha.isoformat()}').hex
            Solicitud.objects.get_or_create(id_solicitud_json=codigo, defaults={
                'estudiante': estudiante, 'materia': materia,
                'fecha_hora_preferida': fecha, 'estado': fila.get('estado') or 'Pendiente',
            })

    @transaction.atomic
    def handle(self, *args, **options):
        tipos = {'estudiantes': 'Estudiante', 'tutores': 'Tutor', 'sesiones': None, 'solicitudes': None}
        if options['archivo']:
            archivos = [options['archivo']]
        else:
            archivos = [options['directorio'] / f'{nombre}.json' for nombre in tipos]
            archivos = [archivo for archivo in archivos if archivo.is_file()]
        if not archivos:
            raise CommandError('No se encontraron archivos JSON. Indica --directorio o --archivo.')
        total = 0
        omitidos = 0
        for archivo in archivos:
            nombre = archivo.stem
            if nombre not in tipos:
                raise CommandError('Usa estudiantes.json, tutores.json, sesiones.json o solicitudes.json.')
            for indice, fila in enumerate(self.leer(archivo), start=1):
                try:
                    if tipos[nombre]:
                        self.perfil(fila, tipos[nombre])
                    else:
                        self.tutoria(fila, nombre)
                except (Estudiante.DoesNotExist, Tutor.DoesNotExist):
                    omitidos += 1
                    self.stderr.write(self.style.WARNING(
                        f'{archivo.name}, registro {indice}: falta el perfil asociado.'
                    ))
                    continue
                except (KeyError, ValueError, ValidationError, InvalidOperation) as error:
                    raise CommandError(f'{archivo.name}, registro {indice}: {error}') from error
                total += 1
        self.stdout.write(self.style.SUCCESS(f'Registros procesados: {total}. Omitidos por falta de perfil: {omitidos}.'))
