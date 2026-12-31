from django import forms
from django.contrib.auth.password_validation import validate_password

from usuarios.models import UsuarioPersonalizado


class RegistroForm(forms.Form):
    nombre = forms.CharField(min_length=2, max_length=100)
    apellido = forms.CharField(min_length=2, max_length=100)
    correo = forms.EmailField(max_length=100)
    tipo = forms.ChoiceField(choices=[('Estudiante', 'Estudiante'), ('Tutor', 'Tutor')])
    contrasena = forms.CharField(strip=False, max_length=128)
    contrasena_confirm = forms.CharField(strip=False, max_length=128)

    def clean_correo(self):
        correo = UsuarioPersonalizado.objects.normalize_email(self.cleaned_data['correo'])
        if UsuarioPersonalizado.objects.filter(correo__iexact=correo).exists():
            raise forms.ValidationError('Ya existe una cuenta con este correo.')
        return correo

    def clean(self):
        datos = super().clean()
        password = datos.get('contrasena')
        if password and datos.get('contrasena_confirm') != password:
            self.add_error('contrasena_confirm', 'Las contraseñas no coinciden.')
        if password:
            usuario = UsuarioPersonalizado(
                correo=datos.get('correo', ''), nombre=datos.get('nombre', ''),
                apellido=datos.get('apellido', ''),
            )
            try:
                validate_password(password, usuario)
            except forms.ValidationError as error:
                self.add_error('contrasena', error)
        return datos


class PerfilForm(forms.Form):
    nombre = forms.CharField(max_length=100)
    apellido = forms.CharField(max_length=100, required=False)
    email = forms.EmailField(max_length=100)
    nivel_academico = forms.CharField(max_length=100, required=False)


class SolicitudForm(forms.Form):
    id_estudiante = forms.CharField(max_length=100, required=False)
    materia = forms.CharField(max_length=100)
    fecha_hora_preferida = forms.DateTimeField(input_formats=['%Y-%m-%dT%H:%M'])


class CalificacionForm(forms.Form):
    id_sesion = forms.CharField(max_length=100)
    calificacion = forms.IntegerField(min_value=1, max_value=5)
