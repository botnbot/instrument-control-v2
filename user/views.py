from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, login
from django.shortcuts import redirect, render
from django.utils.http import url_has_allowed_host_and_scheme

from .forms import LoginForm, UserRegisterForm


def _get_redirect_url(request, default='core:instrument_list'):
    next_url = request.POST.get('next') or request.GET.get('next')
    if next_url and url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}):
        return next_url
    return default


def register_view(request):
    if request.user.is_authenticated:
        return redirect('core:instrument_list')

    if request.method == 'POST':
        form = UserRegisterForm(request.POST)
        if form.is_valid():
            user = form.save(commit=False)
            user.is_active = True
            user.save()

            login(request, user, backend='django.contrib.auth.backends.ModelBackend')
            messages.success(request, f'Добро пожаловать, {user.first_name}! Регистрация прошла успешно.')
            return redirect('core:instrument_list')
    else:
        form = UserRegisterForm()

    return render(request, 'user/register.html', {'form': form})


class RFIDLoginForm(forms.Form):
    rfid_card = forms.CharField(
        label="Приложите карту",
        widget=forms.TextInput(attrs={'autofocus': True, 'placeholder': 'Ожидание карты...', 'class': 'form-control'})
    )


def rfid_login_view(request):
    if request.user.is_authenticated:
        return redirect('core:instrument_list')

    if request.method == 'POST':
        form = RFIDLoginForm(request.POST)
        if form.is_valid():
            rfid = form.cleaned_data['rfid_card'].strip()
            user = authenticate(request, rfid_card=rfid)
            if user is not None:
                login(request, user)
                messages.success(request, f'Добро пожаловать, {user.first_name or user.username}!')
                return redirect(_get_redirect_url(request))
            else:
                messages.error(request, 'Пользователь с такой картой не найден или неактивен.')
    else:
        form = RFIDLoginForm()

    return render(request, 'user/card_login.html', {
        'form': form,
        'debug': settings.DEBUG,
        'rfid_card_length': getattr(settings, 'RFID_CARD_LENGTH', 10),
    })


def login_view(request):
    if request.user.is_authenticated:
        return redirect('core:instrument_list')

    if request.method == 'POST':
        form = LoginForm(request, data=request.POST)
        if form.is_valid():
            user = form.get_user()
            login(request, user)
            messages.success(request, f'Добро пожаловать, {user.first_name or user.username}!')
            return redirect(_get_redirect_url(request))
    else:
        form = LoginForm(request)

    return render(request, 'user/login.html', {
        'form': form,
        'debug': settings.DEBUG,
    })
