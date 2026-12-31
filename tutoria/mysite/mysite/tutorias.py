import json
import unicodedata
from uuid import uuid4

from django.db import transaction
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
    return {
        fecha.replace('T', ' '): estado
        for fecha, estado in datos.items() if estado in ('libre', 'ocupado')
    }


@transaction.atomic
def asignar_solicitud(solicitud_id):
    solicitud = Solicitud.objects.select_for_update().filter(
        pk=solicitud_id, estado='Pendiente'
    ).first()
    if solicitud is None or solicitud.fecha_hora_preferida is None:
        return None

    estudiante = Estudiante.objects.select_for_update().get(pk=solicitud.estudiante_id)
    fecha = solicitud.fecha_hora_preferida
    sesiones = Sesion.objects.filter(fecha_hora=fecha, estado__in=('Confirmada', 'Completada'))
    if sesiones.filter(estudiante=estudiante).exists():
        return None

    # Bloquear en orden de ID para que las asignaciones concurrentes no reserven al mismo tutor.
    tutores = list(Tutor.objects.select_for_update().order_by('pk'))
    disponibles = set(sesiones.filter(tutor__isnull=False).values_list('tutor_id', flat=True))
    fecha_local = timezone.localtime(fecha).strftime('%Y-%m-%d %H:%M')
    materia = normalizar(solicitud.materia)
    candidatos = [
        tutor for tutor in tutores
        if tutor.pk not in disponibles
        and horarios(tutor.disponibilidad).get(fecha_local) == 'libre'
        and materia in map(normalizar, lista_materias(tutor.materias_especialidad))
    ]
    if not candidatos:
        return None

    tutor = max(candidatos, key=lambda candidato: candidato.calificacion_promedio or 0)
    Sesion.objects.create(
        id_sesion_json=f'SES_{uuid4().hex}', estudiante=estudiante, tutor=tutor,
        materia=solicitud.materia, fecha_hora=fecha,
    )
    solicitud.estado = 'Asignada'
    solicitud.save(update_fields=['estado'])
    return tutor
