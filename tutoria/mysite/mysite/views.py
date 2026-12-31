import json
from datetime import datetime, time, timedelta
from functools import wraps

from django import forms
from django.contrib import messages
from django.contrib.auth import authenticate, login as auth_login, logout
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods, require_POST

from usuarios.models import Estudiante, Sesion, Solicitud, Tutor, UsuarioPersonalizado

from .forms import CalificacionForm, PerfilForm, RegistroForm, SolicitudForm
from .tutorias import (
    asignar_solicitud, horarios, lista_materias, normalizar, promedios_tutores, registrar_solicitud,
)


def es_admin(usuario):
    return usuario.is_superuser or usuario.is_staff


def solo_admin(vista):
    @login_required
    @wraps(vista)
    def protegida(request, *args, **kwargs):
        if not es_admin(request.user):
            raise PermissionDenied
        return vista(request, *args, **kwargs)
    return protegida


def identificar_perfil(modelo, codigo, prefijo, campo):
    perfiles = modelo.objects.select_related('usuario')
    perfil = perfiles.filter(**{campo: codigo}).order_by('pk').first()
    if perfil is None and codigo.startswith(prefijo):
        numero = codigo[1:]
        if numero.isascii() and numero.isdecimal() and len(numero) <= 10:
            perfil = perfiles.filter(pk=int(numero)).first()
    return perfil


def datos_perfil(perfil, usuario):
    cuenta = perfil.usuario
    puede_editar = es_admin(usuario) or cuenta.pk == usuario.pk
    datos = {
        'id_usuario': perfil.codigo,
        'nombre': f'{cuenta.nombre} {cuenta.apellido}'.strip(),
        'nombres': cuenta.nombre,
        'apellido': cuenta.apellido,
        'email': cuenta.correo if puede_editar else '',
        'tipo_usuario': cuenta.tipo,
        'puede_editar': puede_editar,
    }
    if isinstance(perfil, Estudiante):
        datos.update(
            nivel_academico=perfil.nivel_academico,
            materias_interes=lista_materias(perfil.materias_interes),
        )
    else:
        datos.update(
            materias_especialidad=lista_materias(perfil.materias_especialidad),
            disponibilidad=horarios(perfil.disponibilidad),
            calificacion_promedio=perfil.calificacion_promedio,
        )
    return datos


def mostrar_errores(request, formulario):
    for errores in formulario.errors.values():
        for error in errores:
            messages.error(request, error)


def index(request):
    return render(request, 'index.html')


@require_http_methods(['GET', 'POST'])
def login(request):
    if request.user.is_authenticated:
        return redirect('home')
    if request.method == 'POST':
        usuario = authenticate(
            request, correo=request.POST.get('email', '').strip(),
            password=request.POST.get('password', ''),
        )
        if usuario:
            auth_login(request, usuario)
            messages.success(request, '¡Bienvenido!')
            return redirect('home')
        messages.error(request, 'Credenciales incorrectas.')
    return render(request, 'login.html')


@login_required
@require_POST
def salir(request):
    logout(request)
    return redirect('index')


@login_required
def home(request):
    return render(request, 'home.html', {'es_admin': es_admin(request.user)})


def procesar_registro(request, plantilla, tipo_fijo=None):
    datos = None
    if request.method == 'POST':
        datos = request.POST.copy()
        if tipo_fijo:
            datos['tipo'] = tipo_fijo
            datos['correo'] = datos.get('email', '')
        formulario = RegistroForm(datos)
        if formulario.is_valid():
            campos = formulario.cleaned_data
            nivel = datos.get('nivel_academico', '').strip()
            if len(nivel) > 100:
                messages.error(request, 'El nivel académico no puede exceder 100 caracteres.')
            else:
                try:
                    with transaction.atomic():
                        usuario = UsuarioPersonalizado.objects.create_user(
                            campos['correo'], campos['contrasena'], nombre=campos['nombre'],
                            apellido=campos['apellido'], tipo=campos['tipo'],
                        )
                        if campos['tipo'] == 'Estudiante':
                            Estudiante.objects.create(
                                usuario=usuario, id_usuario_json=f'E-U{usuario.pk}', nivel_academico=nivel,
                                materias_interes=json.dumps(lista_materias(datos.getlist('materias_interes'))),
                            )
                        else:
                            Tutor.objects.create(usuario=usuario, id_tutor_json=f'T-U{usuario.pk}')
                except IntegrityError:
                    messages.error(request, 'No se pudo guardar la cuenta. Comprueba si el correo ya existe.')
                else:
                    messages.success(request, 'Usuario registrado correctamente.')
                    return redirect('estudiantes_perfil' if tipo_fijo else 'login')
        else:
            mostrar_errores(request, formulario)
    valores = {
        campo: (datos.get(campo, '') if datos is not None else '')
        for campo in ('correo', 'email', 'nombre', 'apellido', 'tipo', 'nivel_academico', 'materias_interes')
    }
    return render(request, plantilla, {'valores': valores})


@require_http_methods(['GET', 'POST'])
def registrar(request):
    return procesar_registro(request, 'registro.html')


@solo_admin
@require_http_methods(['GET', 'POST'])
def registrar_estudiante(request):
    return procesar_registro(request, 'registrar_estudiante.html', 'Estudiante')


@login_required
def tutores_perfil(request):
    subject = request.GET.get('subject', '').strip()
    materia = normalizar(subject)
    fecha = request.GET.get('date', '').strip()
    ahora = timezone.now()
    reservas = Sesion.objects.filter(
        fecha_hora__gt=ahora, estado__in=('Confirmada', 'Completada'), tutor__isnull=False,
    )
    if fecha:
        try:
            dia = datetime.strptime(fecha, '%Y-%m-%d').date()
            inicio_dia = timezone.make_aware(datetime.combine(dia, time.min))
            fin_dia = timezone.make_aware(datetime.combine(dia + timedelta(days=1), time.min))
            # Validar también la conversión a UTC que usa la consulta.
            inicio_dia.utctimetuple()
            fin_dia.utctimetuple()
        except (ValueError, OverflowError):
            messages.error(request, 'Introduce una fecha válida.')
            fecha = ''
        else:
            fecha = dia.isoformat()
            reservas = reservas.filter(fecha_hora__gte=inicio_dia, fecha_hora__lt=fin_dia)
    ocupados = {}
    for tutor_id, inicio in reservas.values_list('tutor_id', 'fecha_hora'):
        ocupados.setdefault(tutor_id, set()).add(timezone.localtime(inicio).strftime('%Y-%m-%d %H:%M'))

    administrador = es_admin(request.user)
    hora_actual = timezone.localtime(ahora).strftime('%Y-%m-%d %H:%M')
    perfiles = list(Tutor.objects.select_related('usuario').order_by('pk'))
    promedios = promedios_tutores(perfiles)
    tutores = []
    for perfil in perfiles:
        activo = perfil.usuario.is_active
        if not activo and (not administrador or fecha or materia):
            continue
        tutor = datos_perfil(perfil, request.user)
        if materia and materia not in map(normalizar, tutor['materias_especialidad']):
            continue
        disponibilidad = {
            hora: estado for hora, estado in tutor['disponibilidad'].items()
            if hora > hora_actual and (not fecha or hora.startswith(fecha + ' '))
        }
        for hora in ocupados.get(perfil.pk, ()):
            disponibilidad[hora] = 'ocupado'
        if fecha and 'libre' not in disponibilidad.values():
            continue

        tutor['activo'] = activo
        tutor['disponibilidad'] = dict(sorted(disponibilidad.items()))
        tutor['calificacion_promedio'] = promedios.get(perfil.pk, perfil.calificacion_promedio)
        tutores.append(tutor)
    return render(request, 'tutores_perfil.html', {
        'tutores': tutores, 'subject': subject, 'fecha': fecha, 'es_admin': administrador,
    })


@login_required
def estudiantes_perfil(request):
    subject = request.GET.get('subject', '').strip()
    materia = normalizar(subject)
    perfiles = Estudiante.objects.select_related('usuario').order_by('pk')
    if not es_admin(request.user):
        perfiles = perfiles.filter(usuario=request.user)
    estudiantes = [datos_perfil(perfil, request.user) for perfil in perfiles]
    return render(request, 'estudiantes_perfil.html', {
        'estudiantes': [
            estudiante for estudiante in estudiantes
            if not materia or materia in map(normalizar, estudiante['materias_interes'])
        ],
        'subject': subject, 'es_admin': es_admin(request.user),
    })


def editar_perfil(request, perfil, plantilla, tipo, destino):
    if perfil is None:
        messages.error(request, 'Perfil no encontrado.')
        return redirect(destino)
    if not es_admin(request.user) and perfil.usuario_id != request.user.pk:
        raise PermissionDenied

    if request.method == 'POST':
        formulario = PerfilForm(request.POST)
        if formulario.is_valid():
            valores = formulario.cleaned_data
            cuenta = perfil.usuario
            cuenta.nombre = valores['nombre']
            if 'apellido' in request.POST:
                cuenta.apellido = valores['apellido']
            cuenta.correo = UsuarioPersonalizado.objects.normalize_email(valores['email']).lower()
            if UsuarioPersonalizado.objects.exclude(pk=cuenta.pk).filter(correo__iexact=cuenta.correo).exists():
                formulario.add_error('email', 'Ya existe una cuenta con este correo.')
            else:
                if tipo == 'estudiante':
                    perfil.nivel_academico = valores['nivel_academico']
                    perfil.materias_interes = json.dumps(lista_materias(request.POST.getlist('materias_interes')))
                    campos = ['nivel_academico', 'materias_interes']
                else:
                    perfil.materias_especialidad = json.dumps(lista_materias(request.POST.getlist('materias')))
                    disponibilidad = {}
                    for fecha, estado in zip(
                        request.POST.getlist('disponibilidad_fecha'),
                        request.POST.getlist('disponibilidad_estado'),
                    ):
                        try:
                            hora = datetime.fromisoformat(fecha)
                            if hora.tzinfo is not None or estado not in ('libre', 'ocupado'):
                                raise ValueError
                            disponibilidad[hora.strftime('%Y-%m-%d %H:%M')] = estado
                        except ValueError:
                            formulario.add_error(None, 'Hay un horario de disponibilidad inválido.')
                    perfil.disponibilidad = json.dumps(disponibilidad)
                    campos = ['materias_especialidad', 'disponibilidad']
                    calificacion = request.POST.get('calificacion_promedio')
                    if es_admin(request.user) and calificacion:
                        campo = forms.DecimalField(min_value=0, max_value=5, max_digits=3, decimal_places=2)
                        try:
                            perfil.calificacion_promedio = campo.clean(calificacion)
                            campos.append('calificacion_promedio')
                        except forms.ValidationError as error:
                            formulario.add_error(None, error)
                if not formulario.errors:
                    try:
                        with transaction.atomic():
                            cuenta.save(update_fields=['nombre', 'apellido', 'correo'])
                            perfil.save(update_fields=campos)
                    except IntegrityError:
                        formulario.add_error('email', 'No se pudo guardar el correo.')
                    else:
                        messages.success(request, 'Perfil actualizado correctamente.')
                        return redirect(destino)
        mostrar_errores(request, formulario)
    return render(request, plantilla, {
        tipo: datos_perfil(perfil, request.user), 'es_admin': es_admin(request.user),
    })


@login_required
@require_http_methods(['GET', 'POST'])
def editar_estudiante(request, id_estudiante):
    perfil = identificar_perfil(Estudiante, id_estudiante, 'E', 'id_usuario_json')
    return editar_perfil(request, perfil, 'editar_estudiante.html', 'estudiante', 'estudiantes_perfil')


@login_required
@require_http_methods(['GET', 'POST'])
def editar_tutor(request, id_tutor):
    perfil = identificar_perfil(Tutor, id_tutor, 'T', 'id_tutor_json')
    return editar_perfil(request, perfil, 'editar_tutor.html', 'tutor', 'tutores_perfil')


def eliminar_perfil(request, perfil, destino):
    if perfil is None:
        messages.error(request, 'Perfil no encontrado.')
    else:
        try:
            perfil.usuario.delete()
        except (ProtectedError, IntegrityError):
            messages.error(request, 'Este perfil tiene solicitudes o sesiones asociadas.')
        else:
            messages.success(request, 'Perfil eliminado correctamente.')
    return redirect(destino)


@solo_admin
@require_POST
def eliminar_estudiante(request, id_estudiante):
    perfil = identificar_perfil(Estudiante, id_estudiante, 'E', 'id_usuario_json')
    return eliminar_perfil(request, perfil, 'estudiantes_perfil')


@solo_admin
@require_POST
def eliminar_tutor(request, id_tutor):
    perfil = identificar_perfil(Tutor, id_tutor, 'T', 'id_tutor_json')
    return eliminar_perfil(request, perfil, 'tutores_perfil')


@login_required
@require_http_methods(['GET', 'POST'])
def solicitar_tutoria(request):
    administrador = es_admin(request.user)
    estudiante = Estudiante.objects.filter(usuario=request.user).first()
    if not administrador and estudiante is None:
        raise PermissionDenied

    if request.method == 'POST':
        formulario = SolicitudForm(request.POST)
        if formulario.is_valid():
            campos = formulario.cleaned_data
            if administrador and campos['id_estudiante']:
                estudiante = identificar_perfil(Estudiante, campos['id_estudiante'], 'E', 'id_usuario_json')
            if estudiante is None:
                formulario.add_error('id_estudiante', 'Estudiante no encontrado.')
            else:
                try:
                    registrar_solicitud(estudiante, campos['materia'], campos['fecha_hora_preferida'])
                except ValidationError as error:
                    formulario.add_error('fecha_hora_preferida', error)
                else:
                    messages.success(request, 'Solicitud registrada correctamente.')
                    return redirect('listar_solicitudes')
        mostrar_errores(request, formulario)
    return render(request, 'solicitud_tutoria.html', {
        'es_admin': administrador, 'estudiante': estudiante, 'valores': request.POST,
    })


@login_required
def listar_solicitudes(request):
    solicitudes = Solicitud.objects.select_related('estudiante').order_by('-fecha_creacion', '-pk')
    if not es_admin(request.user):
        solicitudes = solicitudes.filter(estudiante__usuario=request.user)
    return render(request, 'ver_solicitudes.html', {
        'solicitudes': solicitudes, 'es_admin': es_admin(request.user), 'ahora': timezone.now(),
    })


@solo_admin
@require_POST
def asignar_tutoria_manual(request):
    solicitud_id = request.POST.get('solicitud_id', '')
    if solicitud_id.isascii() and solicitud_id.isdecimal() and len(solicitud_id) <= 10:
        tutor = asignar_solicitud(int(solicitud_id))
        if tutor:
            messages.success(request, f'Tutoría asignada a {tutor.usuario.nombre}.')
            return redirect('listar_solicitudes')
    messages.warning(request, 'No se pudo asignar. Verifica que siga pendiente, que el horario sea futuro y que haya un tutor disponible.')
    return redirect('listar_solicitudes')


@solo_admin
@require_POST
def asignar_tutorias_automaticamente(request):
    pendientes = list(Solicitud.objects.filter(
        estado='Pendiente', fecha_hora_preferida__gt=timezone.now(),
    ).order_by(
        'fecha_creacion', 'pk'
    ).values_list('pk', flat=True))
    exitos = sum(asignar_solicitud(pk) is not None for pk in pendientes)
    messages.info(request, f'Solicitudes asignadas: {exitos}. Sin asignar: {len(pendientes) - exitos}.')
    return redirect('listar_solicitudes')


@login_required
def historial_sesiones(request):
    sesiones = Sesion.objects.select_related('estudiante__usuario', 'tutor__usuario').order_by('-fecha_hora', '-pk')
    administrador = es_admin(request.user)
    if not administrador:
        sesiones = sesiones.filter(Q(estudiante__usuario=request.user) | Q(tutor__usuario=request.user))

    filtros = {filtro: request.GET.get(filtro, '').strip() for filtro in ('materia', 'estudiante', 'tutor')}
    historial = []
    calificaciones = []
    for sesion in sesiones:
        estudiante = sesion.estudiante.codigo if sesion.estudiante else ''
        tutor = sesion.tutor.codigo if sesion.tutor else ''
        nombre_estudiante = (
            f'{sesion.estudiante.usuario.nombre} {sesion.estudiante.usuario.apellido}'.strip()
            if sesion.estudiante else ''
        )
        nombre_tutor = (
            f'{sesion.tutor.usuario.nombre} {sesion.tutor.usuario.apellido}'.strip()
            if sesion.tutor else ''
        )
        datos = {
            'materia': sesion.materia, 'estudiante': f'{estudiante} {nombre_estudiante}',
            'tutor': f'{tutor} {nombre_tutor}',
        }
        if any(normalizar(valor) not in normalizar(datos[campo]) for campo, valor in filtros.items()):
            continue
        calificacion = sesion.calificacion_dada
        if sesion.estado == 'Completada' and calificacion:
            calificaciones.append(calificacion)
        historial.append({
            'id_sesion': sesion.id_sesion_json, 'id_estudiante': estudiante, 'id_tutor': tutor,
            'materia': sesion.materia, 'estado': sesion.estado, 'comentarios': sesion.comentarios,
            'nombre_estudiante': nombre_estudiante, 'nombre_tutor': nombre_tutor,
            'fecha_formateada': (
                timezone.localtime(sesion.fecha_hora).strftime('%d/%m/%Y %H:%M')
                if sesion.fecha_hora else 'Fecha no disponible'
            ),
            'estrellas': '★' * (calificacion or 0), 'calificacion_dada': calificacion,
            'puede_completar': administrador or (
                sesion.estudiante is not None and sesion.estudiante.usuario_id == request.user.pk
            ),
        })
    return render(request, 'historial_sesiones.html', {
        'sesiones': historial, 'total_sesiones': len(historial),
        'sesiones_completadas': sum(sesion['estado'] == 'Completada' for sesion in historial),
        'promedio_calificaciones': round(sum(calificaciones) / len(calificaciones), 1) if calificaciones else 0,
        'filtros': filtros,
    })


@login_required
@require_POST
def completar_sesion(request):
    formulario = CalificacionForm(request.POST)
    if not formulario.is_valid():
        mostrar_errores(request, formulario)
        return redirect('historial_sesiones')
    campos = formulario.cleaned_data
    sesiones = Sesion.objects.all()
    if not es_admin(request.user):
        sesiones = sesiones.filter(estudiante__usuario=request.user)
    sesion = get_object_or_404(sesiones, id_sesion_json=campos['id_sesion'])
    actualizadas = Sesion.objects.filter(pk=sesion.pk, estado='Confirmada').update(
        estado='Completada', calificacion_dada=campos['calificacion'],
    )
    if actualizadas:
        messages.success(request, 'Sesión completada correctamente.')
    else:
        messages.warning(request, 'Solo se pueden completar las sesiones confirmadas.')
    return redirect('historial_sesiones')
