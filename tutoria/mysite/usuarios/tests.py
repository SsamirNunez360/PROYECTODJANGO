import json
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier

from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import connections
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from mysite.tutorias import registrar_solicitud

from .models import Estudiante, Sesion, Solicitud, Tutor, UsuarioPersonalizado


@override_settings(
    ALLOWED_HOSTS=['testserver'],
    SECURE_SSL_REDIRECT=False,
    PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'],
)
class FlujosTutoriaTests(TestCase):
    password = 'Clave-de-pruebas-908!'
    datos_registro = {
        'nombre': 'Ana', 'apellido': 'López', 'correo': 'ana@example.test', 'tipo': 'Estudiante',
        'contrasena': password, 'contrasena_confirm': password,
    }

    def setUp(self):
        self.admin = UsuarioPersonalizado.objects.create_superuser(
            'admin@example.test', self.password, nombre='Luz', apellido='Paz',
        )
        self.cuenta = UsuarioPersonalizado.objects.create_user(
            'estudiante@example.test', self.password, nombre='Eva', apellido='Ríos', tipo='Estudiante',
        )
        self.estudiante = Estudiante.objects.create(usuario=self.cuenta, id_usuario_json='E-ANTIGUO')
        self.cuenta_tutor = UsuarioPersonalizado.objects.create_user(
            'tutor@example.test', self.password, nombre='Daniel', apellido='Lago', tipo='Tutor',
        )
        self.hora = timezone.localtime().replace(second=0, microsecond=0) + timedelta(days=2)
        self.tutor = Tutor.objects.create(
            usuario=self.cuenta_tutor, materias_especialidad='["Matemáticas"]',
            disponibilidad=json.dumps({self.hora.strftime('%Y-%m-%d %H:%M'): 'libre'}),
        )

    def solicitar(self, materia='matematicas'):
        self.client.force_login(self.cuenta)
        respuesta = self.client.post(reverse('solicitud_tutoria'), {
            'materia': materia, 'fecha_hora_preferida': self.hora.strftime('%Y-%m-%dT%H:%M'),
        })
        self.assertRedirects(respuesta, reverse('listar_solicitudes'))
        return Solicitud.objects.latest('pk')

    def test_registro_crea_cuenta_y_perfil_y_comprueba_duplicados(self):
        self.assertRedirects(self.client.post(reverse('registrar'), self.datos_registro), reverse('login'))
        cuenta = UsuarioPersonalizado.objects.get(correo='ana@example.test')
        self.assertTrue(cuenta.check_password(self.password))
        self.assertTrue(Estudiante.objects.filter(usuario=cuenta).exists())
        duplicado = self.client.post(reverse('registrar'), {**self.datos_registro, 'correo': 'ANA@example.test'})
        self.assertContains(duplicado, 'Ya existe una cuenta')
        self.assertEqual(UsuarioPersonalizado.objects.filter(correo__iexact='ana@example.test').count(), 1)

    def test_registro_publico_rechaza_administrador_y_contrasenas_distintas(self):
        for campos in ({'tipo': 'Admin'}, {'contrasena_confirm': 'diferente'}):
            with self.subTest(campos=campos):
                self.assertEqual(self.client.post(reverse('registro'), {**self.datos_registro, **campos}).status_code, 200)
                self.assertFalse(UsuarioPersonalizado.objects.filter(correo='ana@example.test').exists())

    def test_inicio_cierre_y_cuenta_inactiva(self):
        self.assertRedirects(self.client.get(reverse('home')), '/login/?next=/home/')
        credenciales = {'email': self.cuenta.correo.upper(), 'password': self.password}
        self.assertRedirects(self.client.post(reverse('iniciar'), credenciales), reverse('home'))
        self.assertEqual(self.client.get(reverse('salir')).status_code, 405)
        self.assertRedirects(self.client.post(reverse('salir')), reverse('index'))
        self.cuenta.is_active_db = '0'
        self.cuenta.save(update_fields=['is_active_db'])
        self.assertContains(self.client.post(reverse('login'), credenciales), 'Credenciales incorrectas')

    def test_estudiante_registrado_por_administracion(self):
        self.client.force_login(self.admin)
        respuesta = self.client.post(reverse('registrar_estudiante'), {
            **self.datos_registro, 'email': self.datos_registro['correo'], 'nivel_academico': 'Bachillerato',
            'materias_interes': 'Inglés, Física',
        })
        self.assertRedirects(respuesta, reverse('estudiantes_perfil'))
        estudiante = Estudiante.objects.get(usuario__correo='ana@example.test')
        self.assertEqual(json.loads(estudiante.materias_interes), ['Inglés', 'Física'])

    def test_editar_perfil_y_validar_propietario(self):
        enlace = reverse('editar_tutor', args=[self.tutor.codigo])
        self.client.force_login(self.cuenta)
        self.assertEqual(self.client.get(enlace).status_code, 403)
        self.client.force_login(self.cuenta_tutor)
        self.assertContains(self.client.get(enlace), 'Daniel')
        respuesta = self.client.post(enlace, {
            'nombre': 'Daniel', 'apellido': 'Lagos', 'email': self.cuenta_tutor.correo,
            'materias': ['Física'], 'disponibilidad_fecha': [self.hora.strftime('%Y-%m-%dT%H:%M')],
            'disponibilidad_estado': ['libre'], 'calificacion_promedio': '5',
        })
        self.assertRedirects(respuesta, reverse('tutores_perfil'))
        self.tutor.refresh_from_db()
        self.assertEqual(json.loads(self.tutor.materias_especialidad), ['Física'])
        self.assertEqual(self.tutor.calificacion_promedio, 0)
        self.assertEqual(self.tutor.usuario.apellido, 'Lagos')

    def test_filtros_de_tutor_y_privacidad(self):
        self.client.force_login(self.cuenta)
        respuesta = self.client.get(reverse('tutores_perfil'), {
            'subject': 'Matematicas', 'date': self.hora.date().isoformat(),
        })
        self.assertContains(respuesta, 'Daniel Lago')
        self.assertNotContains(respuesta, self.cuenta_tutor.correo)
        self.assertNotContains(self.client.get(reverse('tutores_perfil'), {'subject': 'Física'}), 'Daniel Lago')

    def test_solicitud_valida_fecha_y_utiliza_el_perfil_de_la_sesion(self):
        self.client.force_login(self.cuenta)
        self.assertContains(self.client.post(reverse('solicitud_tutoria'), {
            'materia': 'Física', 'fecha_hora_preferida': 'fecha inválida',
        }), 'fecha')
        self.assertFalse(Solicitud.objects.exists())
        solicitud = self.solicitar()
        self.assertEqual(solicitud.estudiante, self.estudiante)
        self.assertEqual(solicitud.fecha_hora_preferida, self.hora)

    def test_asignar_y_completar_de_principio_a_fin(self):
        solicitud = self.solicitar()
        manual = reverse('asignar_tutoria_manual')
        self.assertEqual(self.client.post(manual, {'solicitud_id': solicitud.pk}).status_code, 403)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(manual).status_code, 405)
        self.assertContains(self.client.get(reverse('listar_solicitudes')), 'E-ANTIGUO')
        for _ in range(2):
            self.assertRedirects(self.client.post(manual, {'solicitud_id': solicitud.pk}), reverse('listar_solicitudes'))
        solicitud.refresh_from_db()
        self.assertEqual(solicitud.estado, 'Asignada')
        sesion = Sesion.objects.get(tutor=self.tutor)
        self.assertNotContains(self.client.get(reverse('tutores_perfil'), {
            'date': self.hora.date().isoformat(),
        }), 'Daniel Lago')
        completar = reverse('completar_sesion')
        self.client.force_login(self.cuenta_tutor)
        self.assertEqual(self.client.post(completar, {
            'id_sesion': sesion.id_sesion_json, 'calificacion': 5,
        }).status_code, 404)
        self.client.force_login(self.cuenta)
        for calificacion in ('8', '4', '1'):
            self.assertRedirects(self.client.post(completar, {
                'id_sesion': sesion.id_sesion_json, 'calificacion': calificacion,
            }), reverse('historial_sesiones'))
        sesion.refresh_from_db()
        self.assertEqual(sesion.estado, 'Completada')
        self.assertEqual(sesion.calificacion_dada, 4)
        self.assertContains(self.client.get(reverse('historial_sesiones'), {'tutor': 'Daniel'}), '★★★★')

    def test_asignacion_automatica_no_reserva_dos_veces_el_mismo_horario(self):
        primera = self.solicitar()
        segunda_cuenta = UsuarioPersonalizado.objects.create_user('otro@example.test', self.password)
        segundo_perfil = Estudiante.objects.create(usuario=segunda_cuenta)
        segunda = Solicitud.objects.create(
            id_solicitud_json='segunda', estudiante=segundo_perfil,
            materia=primera.materia, fecha_hora_preferida=primera.fecha_hora_preferida,
        )
        self.client.force_login(self.admin)
        self.assertRedirects(
            self.client.post(reverse('asignar_tutorias_automaticamente')), reverse('listar_solicitudes')
        )
        self.assertEqual(Sesion.objects.count(), 1)
        segunda.refresh_from_db()
        self.assertEqual(segunda.estado, 'Pendiente')

    def test_eliminacion_exige_post_csrf_y_conserva_historial(self):
        url = reverse('eliminar_estudiante', args=[self.estudiante.codigo])
        solicitud = self.solicitar()
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(url).status_code, 405)
        con_csrf = Client(enforce_csrf_checks=True)
        con_csrf.force_login(self.admin)
        self.assertEqual(con_csrf.post(url).status_code, 403)
        respuesta = self.client.post(url, follow=True)
        self.assertContains(respuesta, 'solicitudes o sesiones asociadas')
        solicitud.delete()
        self.assertRedirects(self.client.post(url), reverse('estudiantes_perfil'))
        self.assertFalse(UsuarioPersonalizado.objects.filter(pk=self.cuenta.pk).exists())

    def test_solicitud_repetida_y_horario_reservado(self):
        solicitud = self.solicitar('  Matemáticas  ')
        datos = {
            'materia': 'matematicas',
            'fecha_hora_preferida': self.hora.strftime('%Y-%m-%dT%H:%M:%S'),
        }
        respuesta = self.client.post(reverse('solicitud_tutoria'), datos)
        self.assertContains(respuesta, 'Ya hay una solicitud pendiente')
        self.assertEqual(Solicitud.objects.count(), 1)

        Sesion.objects.create(
            id_sesion_json='hora-reservada', estudiante=self.estudiante,
            tutor=self.tutor, materia=solicitud.materia,
            fecha_hora=self.hora + timedelta(seconds=10),
        )
        respuesta = self.client.post(reverse('solicitud_tutoria'), datos)
        self.assertContains(respuesta, 'ya tiene una tutoría en este horario')
        self.assertEqual(Solicitud.objects.count(), 1)

    def test_no_ofrece_tutores_inactivos_ni_asigna_solicitudes_vencidas(self):
        solicitud = self.solicitar()
        self.cuenta_tutor.is_active_db = '0'
        self.cuenta_tutor.save(update_fields=['is_active_db'])
        self.assertNotContains(self.client.get(reverse('tutores_perfil')), 'Daniel Lago')
        self.client.force_login(self.admin)
        url = reverse('asignar_tutoria_manual')
        self.client.post(url, {'solicitud_id': solicitud.pk})
        self.assertFalse(Sesion.objects.exists())

        self.cuenta_tutor.is_active_db = '1'
        self.cuenta_tutor.save(update_fields=['is_active_db'])
        pasado = self.hora - timedelta(days=3)
        self.tutor.disponibilidad = json.dumps({pasado.strftime('%Y-%m-%d %H:%M'): 'libre'})
        self.tutor.save(update_fields=['disponibilidad'])
        solicitud.fecha_hora_preferida = pasado
        solicitud.save(update_fields=['fecha_hora_preferida'])
        self.assertContains(self.client.get(reverse('listar_solicitudes')), 'Vencida')
        self.client.post(url, {'solicitud_id': solicitud.pk})
        self.client.post(reverse('asignar_tutorias_automaticamente'))
        self.assertFalse(Sesion.objects.exists())

    def test_promedio_real_se_muestra_y_tiene_prioridad_al_asignar(self):
        solicitud = self.solicitar()
        otra_cuenta = UsuarioPersonalizado.objects.create_user(
            'candidato@example.test', self.password, nombre='Marta', apellido='León', tipo='Tutor',
        )
        otro_tutor = Tutor.objects.create(
            usuario=otra_cuenta, materias_especialidad='["Matemáticas"]',
            disponibilidad=self.tutor.disponibilidad, calificacion_promedio=3,
        )
        self.tutor.calificacion_promedio = 5
        self.tutor.save(update_fields=['calificacion_promedio'])
        for tutor, calificacion, estado, codigo in (
            (self.tutor, 2, 'Completada', 'baja1'),
            (self.tutor, 3, 'Completada', 'baja2'),
            (self.tutor, 5, 'Cancelada', 'cancelada'),
            (otro_tutor, 4, 'Completada', 'alta'),
        ):
            Sesion.objects.create(
                id_sesion_json=codigo, estudiante=self.estudiante, tutor=tutor,
                materia='Matemáticas', fecha_hora=self.hora - timedelta(days=3),
                estado=estado, calificacion_dada=calificacion,
            )
        respuesta = self.client.get(reverse('tutores_perfil'), {'subject': 'matematicas'})
        promedios = {tutor['nombre']: tutor['calificacion_promedio'] for tutor in respuesta.context['tutores']}
        self.assertEqual(promedios, {'Daniel Lago': 2.5, 'Marta León': 4})
        self.assertContains(respuesta, 'name="subject" class="form-control" value="matematicas"')
        self.client.force_login(self.admin)
        self.client.post(reverse('asignar_tutoria_manual'), {'solicitud_id': solicitud.pk})
        self.assertEqual(Sesion.objects.get(fecha_hora=self.hora).tutor, otro_tutor)

    def test_importar_sin_crear_duplicados_ni_contrasenas_predeterminadas(self):
        with TemporaryDirectory() as carpeta:
            ruta = Path(carpeta) / 'estudiantes.json'
            ruta.write_text(json.dumps([{
                'id_usuario': 'E-OTRO', 'nombre': 'Lía Rodríguez', 'email': 'lia@example.test',
                'materias_interes': ['Inglés'],
            }]), encoding='utf-8')
            for _ in range(2):
                call_command('cargar_usuarios_desde_json', '--archivo', str(ruta), verbosity=0)
        cuenta = UsuarioPersonalizado.objects.get(correo='lia@example.test')
        self.assertFalse(cuenta.has_usable_password())
        self.assertEqual(Estudiante.objects.get(usuario=cuenta).codigo, 'E-OTRO')


class SolicitudesConcurrentesTests(TransactionTestCase):
    def test_dos_envios_simultaneos_crean_una_sola_solicitud(self):
        cuenta = UsuarioPersonalizado.objects.create_user('concurrente@example.test', tipo='Estudiante')
        estudiante = Estudiante.objects.create(usuario=cuenta)
        fecha = timezone.now().replace(second=0, microsecond=0) + timedelta(days=1)
        barrera = Barrier(2, timeout=10)

        def enviar(materia):
            try:
                barrera.wait()
                registrar_solicitud(estudiante, materia, fecha)
            except ValidationError as error:
                self.assertIn('Ya hay una solicitud pendiente', error.messages[0])
                return False
            finally:
                connections.close_all()
            return True

        with ThreadPoolExecutor(max_workers=2) as ejecutor:
            resultados = list(ejecutor.map(enviar, ['Matemáticas', 'matematicas']))
        self.assertEqual(sorted(resultados), [False, True])
        self.assertEqual(Solicitud.objects.filter(estudiante=estudiante).count(), 1)
