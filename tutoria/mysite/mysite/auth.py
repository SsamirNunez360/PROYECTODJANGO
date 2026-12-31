from django.contrib.auth import authenticate


class AuthService:
    def __init__(self, plataforma):
        self.plataforma = plataforma

    def iniciar_sesion(self, email, password):
        return authenticate(correo=email.strip() if email else '', password=password)
