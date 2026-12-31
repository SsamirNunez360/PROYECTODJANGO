import json
import unicodedata
from datetime import datetime, timedelta
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Avg
from django.utils import timezone

from usuarios.models import Estudiante, Sesion, Solicitud, Tutor


def normalizar(texto):
    return ''.join(
        caracter for caracter in unicodedata.normalize('NFD', texto.casefold().strip())
        if not unicodedata.combining(caracter)
    )


def lista_materias(valor):
    if isinstance(valor, str):
        try:
            valor = json.loads(valor)
        except ValueError:
            pass
    if isinstance(valor, str):
        valor = [valor]
    if not isinstance(valor, list):
        return []
    return list(dict.fromkeys(
        materia.strip() for texto in valor if isinstance(texto, str)
        for materia in texto.split(',') if materia.strip()
    ))


def horarios(valor):
    try:
        datos = json.loads(valor or '{}')
    except ValueError:
        return {}
    if not isinstance(datos, dict):
        return {}
    horarios_validos = {}
    for fecha, estado in datos.items():
        if isinstance(estado, str) and estado.lower() in ('libre', 'ocupado'):
            try:
                hora = datetime.fromisoformat(fecha)
            except ValueError:
                continue
            if hora.tzinfo is None:
                horarios_validos[hora.strftime('%Y-%m-%d %H:%M')] = estado.lower()
    return horarios_validos


def sesiones_en_horario(fecha):
    inicio = fecha.replace(second=0, microsecond=0)
    return Sesion.objects.filter(
        fecha_hora__gte=inicio, fecha_hora__lt=inicio + timedelta(minutes=1),
        estado__in=('Confirmada', 'Completada'),
    )


def promedios_tutores(tutores):
    return dict(Sesion.objects.filter(
        tutor_id__in=[tutor.pk for tutor in tutores],
        estado='Completada', calificacion_dada__range=(1, 5),
    ).order_by().values('tutor_id').annotate(
        promedio=Avg('calificacion_dada'),
    ).values_list('tutor_id', 'promedio'))


@transaction.atomic
def registrar_solicitud(estudiante, materia, fecha):
    estudiante = Estudiante.objects.select_for_update().get(pk=estudiante.pk)
    fecha = fecha.replace(second=0, microsecond=0)
    if not estudiante.usuario.is_active:
        raise ValidationError('La cuenta del estudiante está inactiva.')
    if fecha <= timezone.now():
        raise ValidationError('Selecciona un horario futuro.')
    if sesiones_en_horario(fecha).filter(estudiante=estudiante).exists():
        raise ValidationError('El estudiante ya tiene una tutoría en este horario.')

    pendientes = Solicitud.objects.filter(
        estudiante=estudiante, estado='Pendiente',
        fecha_hora_preferida__gte=fecha, fecha_hora_preferida__lt=fecha + timedelta(minutes=1),
    ).values_list('materia', flat=True)
    if normalizar(materia) in map(normalizar, pendientes):
        raise ValidationError('Ya hay una solicitud pendiente para esta materia y horario.')
    return Solicitud.objects.create(
        id_solicitud_json=f'SOL_{uuid4().hex}', estudiante=estudiante,
        materia=materia, fecha_hora_preferida=fecha,
    )


@transaction.atomic
def asignar_solicitud(solicitud_id):
    solicitud = Solicitud.objects.select_for_update().filter(
        pk=solicitud_id, estado='Pendiente'
    ).first()
    if solicitud is None or solicitud.fecha_hora_preferida is None:
        return None

    estudiante = Estudiante.objects.select_for_update().get(pk=solicitud.estudiante_id)
    fecha = solicitud.fecha_hora_preferida
    if fecha <= timezone.now() or not estudiante.usuario.is_active:
        return None

    sesiones = sesiones_en_horario(fecha)
    if sesiones.filter(estudiante=estudiante).exists():
        return None

    # Bloquear en orden de ID para que las asignaciones concurrentes no reserven al mismo tutor.
    tutores = list(Tutor.objects.select_for_update().order_by('pk').prefetch_related('usuario'))
    ocupados = set(sesiones.filter(tutor__isnull=False).values_list('tutor_id', flat=True))
    fecha_local = timezone.localtime(fecha).strftime('%Y-%m-%d %H:%M')
    materia = normalizar(solicitud.materia)
    candidatos = [
        tutor for tutor in tutores
        if tutor.usuario.is_active and tutor.pk not in ocupados
        and horarios(tutor.disponibilidad).get(fecha_local) == 'libre'
        and materia in map(normalizar, lista_materias(tutor.materias_especialidad))
    ]
    if not candidatos:
        return None

    promedios = promedios_tutores(candidatos)
    tutor = max(candidatos, key=lambda candidato: promedios.get(candidato.pk, candidato.calificacion_promedio or 0))
    Sesion.objects.create(
        id_sesion_json=f'SES_{uuid4().hex}', estudiante=estudiante, tutor=tutor,
        materia=solicitud.materia, fecha_hora=fecha,
    )
    solicitud.estado = 'Asignada'
    solicitud.save(update_fields=['estado'])
    return tutor
