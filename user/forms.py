from django import forms
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm

from .models import User


class UserRegisterForm(UserCreationForm):
    email = forms.EmailField(required=False, label="Email")
    first_name = forms.CharField(max_length=30, required=True, label="Имя")
    last_name = forms.CharField(max_length=30, required=True, label="Фамилия")
    rfid_card = forms.CharField(max_length=20, required=False, label="Номер RFID-карты")

    class Meta:
        model = User
        fields = ['username', 'email', 'first_name', 'last_name', 'rfid_card', 'password1', 'password2']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs.update({'class': 'form-control'})

    def clean_rfid_card(self):
        rfid = self.cleaned_data.get('rfid_card', '').strip()
        return rfid or None


class LoginForm(AuthenticationForm):
    username = forms.CharField(
        label="Имя пользователя (табельный номер)",
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Введите логин'})
    )
    password = forms.CharField(
        label="Пароль",
        widget=forms.PasswordInput(attrs={'class': 'form-control', 'placeholder': 'Введите пароль'})
    )
