import os
import subprocess
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from django.conf import settings
from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required, user_passes_test
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, DurationField, ExpressionWrapper, F, Q
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.views.decorators.http import require_POST
from django.views.generic import CreateView, DeleteView, DetailView, ListView, UpdateView

from .forms import InstrumentForm, RelocationForm, RepairForm, RepairerForm
from .models import Category, ConsumableIssue, Consumables, Instrument, Relocation, Repair, Repairer, WriteOff
from .services.timecontrol import sync_users_from_timecontrol

User = get_user_model()


# ========== ПРАВА ДОСТУПА И МИКСИНЫ ==========

def is_storekeeper_or_admin(user):
    return user.is_superuser or user.groups.filter(name__in=['Администрация', 'Кладовщики']).exists()


def is_admin_or_superuser(user):
    return user.is_superuser or user.groups.filter(name='Администрация').exists()


def is_superuser(user):
    return user.is_superuser


class StorekeeperRequiredMixin(LoginRequiredMixin, UserPassesTestMixin):
    def test_func(self):
        return is_storekeeper_or_admin(self.request.user)

    def handle_no_permission(self):
        if not self.request.user.is_authenticated:
            return super().handle_no_permission()
        messages.error(self.request, "У вас нет прав для выполнения этого действия.")
        return redirect('core:instrument_list')


# === Инструменты ===

def search_instruments(request):
    query = request.GET.get('q', '').strip()
    if query:
        instruments = Instrument.objects.filter(is_deleted=False).filter(Q(inventory_N__icontains=query) | Q(name__icontains=query) | Q(id__iexact=query))[:10]
    else:
        instruments = Instrument.objects.none()

    data = [{'id': inst.id, 'text': f"{inst.inventory_N} - {inst.name}"} for inst in instruments]
    return JsonResponse({'results': data})


class InstrumentDetailView(DetailView):
    model = Instrument
    template_name = 'core/instruments/instrument_detail.html'
    context_object_name = 'instrument'


class InstrumentCreateView(StorekeeperRequiredMixin, CreateView):
    model = Instrument
    form_class = InstrumentForm
    template_name = 'core/instruments/instruments_form.html'
    success_url = reverse_lazy('core:instrument_list')


class InstrumentUpdateView(StorekeeperRequiredMixin, UpdateView):
    model = Instrument
    form_class = InstrumentForm
    template_name = 'core/instruments/instruments_form.html'
    success_url = reverse_lazy('core:instrument_list')


class InstrumentDeleteView(LoginRequiredMixin, DeleteView):
    model = Instrument
    template_name = 'core/instruments/instrument_confirm_delete.html'
    success_url = reverse_lazy('core:instrument_list')

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()

        if not is_admin_or_superuser(request.user):
            messages.error(request, "Удалять инструменты может только администрация или суперпользователь.")
            return redirect('core:instrument_list')

        instrument = self.get_object()
        if instrument.status != Instrument.STATUS_WRITTEN_OFF:
            messages.error(request, "Можно удалять только списанные инструменты.")
            return redirect('core:instrument_list')

        return super().dispatch(request, *args, **kwargs)

    def form_valid(self, form):
        success_url = self.get_success_url()
        self.object.is_deleted = True
        self.object.save(update_fields=['is_deleted'])
        messages.success(self.request, f'Инструмент "{self.object.name}" удалён (перемещён в архив).')
        return redirect(success_url)


@login_required
def write_off_instrument(request, pk):
    instrument = get_object_or_404(Instrument, pk=pk)

    if not is_admin_or_superuser(request.user):
        messages.error(request, "У вас нет прав на списание инструментов. Действие доступно только администрации.")
        return redirect('core:instrument_list')

    if instrument.status != Instrument.STATUS_BROKEN:
        messages.error(request, "Списывать можно только сломанные инструменты.")
        return redirect('core:instrument_list')

    if request.method == 'POST':
        reason = request.POST.get('reason', '').strip()
        if not reason:
            messages.error(request, "Укажите причину списания.")
            return redirect('core:instrument_detail', pk=instrument.pk)

        with transaction.atomic():
            WriteOff.objects.create(instrument=instrument, reason=reason, user=request.user, )
            instrument.status = Instrument.STATUS_WRITTEN_OFF
            instrument.assigned_to = None
            instrument.save(update_fields=['status', 'assigned_to'])

        messages.success(request, f'Инструмент "{instrument.name}" списан.')
        return redirect('core:instrument_list')

    return redirect('core:instrument_detail', pk=instrument.pk)


# === Ремонтники ===

class RepairerListView(ListView):
    model = Repairer
    template_name = 'core/repairers/repairers_list.html'
    context_object_name = 'repairers'


class RepairerCreateView(StorekeeperRequiredMixin, CreateView):
    model = Repairer
    form_class = RepairerForm
    template_name = 'core/repairers/repairers_form.html'
    success_url = reverse_lazy('core:repairer_list')


# === Ремонты ===

class RepairListView(ListView):
    model = Repair
    template_name = 'core/repairs/repairs_list.html'
    context_object_name = 'repairs'

    def get_queryset(self):
        queryset = super().get_queryset().select_related('instrument', 'repairer')
        queryset = queryset.annotate(duration_days=ExpressionWrapper(F('date_of_receipt_from_repair') - F('date_of_delivery_for_repair'), output_field=DurationField()))

        sort = self.request.GET.get('sort', 'date_of_delivery_for_repair')
        order = self.request.GET.get('order', 'desc')

        if sort == 'duration':
            sort = 'duration_days'

        allowed_sort_fields = ['instrument__name', 'repairer__name', 'date_of_delivery_for_repair', 'date_of_receipt_from_repair', 'duration_days', ]
        if sort in allowed_sort_fields:
            if order == 'desc':
                sort = '-' + sort
            queryset = queryset.order_by(sort)

        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['current_sort'] = self.request.GET.get('sort', 'date_of_delivery_for_repair')
        context['current_order'] = self.request.GET.get('order', 'desc')
        return context


class RepairCreateView(StorekeeperRequiredMixin, CreateView):
    model = Repair
    form_class = RepairForm
    template_name = 'core/repairs/repairs_form.html'
    success_url = reverse_lazy('core:repair_list')

    def get_initial(self):
        initial = super().get_initial()
        instrument_id = self.request.GET.get('instrument')
        if instrument_id:
            initial['instrument'] = instrument_id
        return initial


class InstrumentListView(ListView):
    model = Instrument
    template_name = 'core/instruments/instrument_list.html'
    context_object_name = 'instruments'
    paginate_by = 10

    def get_queryset(self):
        queryset = (Instrument.objects.filter(is_deleted=False).select_related('category', 'assigned_to').prefetch_related('repairs'))

        status = self.request.GET.get('status', '').strip()
        if status == 'ALL':
            pass
        elif status:
            queryset = queryset.filter(status=status)
        elif self.request.GET.get('show_written_off') != '1':
            queryset = queryset.exclude(status=Instrument.STATUS_WRITTEN_OFF)

        query = self.request.GET.get('q', '').strip()
        if query:
            queryset = queryset.filter(Q(inventory_N__icontains=query) | Q(name__icontains=query))

        category_id = self.request.GET.get('category')
        if category_id:
            queryset = queryset.filter(category_id=category_id)

        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['categories'] = Category.objects.all()
        context['status_choices'] = Instrument.STATUS_CHOICES
        context['current_status'] = self.request.GET.get('status', '').strip()
        context['search_query'] = self.request.GET.get('q', '').strip()
        context['show_written_off'] = self.request.GET.get('show_written_off') == '1'
        return context


@login_required
def issue_instrument(request):
    if not is_storekeeper_or_admin(request.user):
        messages.error(request, "У вас нет прав на выдачу инструментов.")
        return redirect('core:instrument_list')

    user_to_assign = None
    rfid_error = None

    if request.method == 'POST' and 'rfid_card' in request.POST:
        rfid = request.POST.get('rfid_card', '').strip()
        if rfid:
            stripped_rfid = rfid.lstrip('0')
            padded_rfid = rfid.zfill(getattr(settings, 'RFID_CARD_LENGTH', 10))
            user_to_assign = User.objects.filter(Q(rfid_card=rfid) | Q(rfid_card=stripped_rfid) | Q(rfid_card=padded_rfid), is_active=True, ).first()
            if user_to_assign:
                messages.success(request, f'Пользователь найден: {user_to_assign}')
            else:
                rfid_error = "Пользователь с такой картой не найден или неактивен."

    if request.method == 'POST' and 'instrument_id' in request.POST:
        instrument = get_object_or_404(Instrument, pk=request.POST.get('instrument_id'))
        user_id = request.POST.get('user_id')
        user_to_assign = get_object_or_404(User, pk=user_id)

        if instrument.status != Instrument.STATUS_IN_USE:
            messages.error(request, "Можно выдавать только инструменты со статусом «В работе».")
        elif instrument.assigned_to:
            messages.warning(request, f'Инструмент уже закреплён за {instrument.assigned_to}.')
        else:
            instrument.assigned_to = user_to_assign
            instrument.save(update_fields=['assigned_to'])
            messages.success(request, f'Инструмент "{instrument.name}" выдан пользователю {user_to_assign}.')
            return redirect('core:issue_instrument')

    available_instruments = Instrument.objects.filter(is_deleted=False, status=Instrument.STATUS_IN_USE, assigned_to__isnull=True).select_related('category')

    return render(request, 'core/instruments/issue_instrument.html', {
        'user_to_assign': user_to_assign,
        'rfid_error': rfid_error,
        'available_instruments': available_instruments,
        'debug': settings.DEBUG,
        'rfid_card_length': getattr(settings, 'RFID_CARD_LENGTH', 10),
    })


# === Сдача инструмента ===
@login_required
def return_instrument(request):
    if not is_storekeeper_or_admin(request.user):
        messages.error(request, "У вас нет прав на прием инструментов.")
        return redirect('core:instrument_list')

    user_to_return = None
    rfid_error = None

    if request.method == 'POST' and 'rfid_card' in request.POST:
        rfid = request.POST.get('rfid_card', '').strip()
        if rfid:
            stripped_rfid = rfid.lstrip('0')
            padded_rfid = rfid.zfill(getattr(settings, 'RFID_CARD_LENGTH', 10))
            user_to_return = User.objects.filter(Q(rfid_card=rfid) | Q(rfid_card=stripped_rfid) | Q(rfid_card=padded_rfid), is_active=True, ).first()
            if user_to_return:
                messages.success(request, f'Пользователь найден: {user_to_return}')
            else:
                rfid_error = "Пользователь с такой картой не найден или неактивен."

    if request.method == 'POST' and 'instrument_id' in request.POST:
        instrument = get_object_or_404(Instrument, pk=request.POST.get('instrument_id'))
        previous_user = instrument.assigned_to

        if previous_user is None:
            messages.warning(request, f'Инструмент "{instrument.name}" и так ни за кем не закреплен.')
        else:
            with transaction.atomic():
                instrument.assigned_to = None
                instrument.save(update_fields=['assigned_to'])
            messages.success(request, f'Инструмент "{instrument.name}" успешно возвращён на склад.')
            return redirect(f"{reverse_lazy('core:return_instrument')}?user_id={previous_user.pk}")

    user_instruments = []
    if user_to_return:
        user_instruments = Instrument.objects.filter(is_deleted=False, assigned_to=user_to_return).select_related('category')
    elif request.method == 'GET' and request.GET.get('user_id'):
        user_to_return = get_object_or_404(User, pk=request.GET.get('user_id'))
        user_instruments = Instrument.objects.filter(is_deleted=False, assigned_to=user_to_return).select_related('category')

    return render(request, 'core/instruments/return_instrument.html', {
        'user_to_return': user_to_return,
        'rfid_error': rfid_error,
        'user_instruments': user_instruments,
        'debug': settings.DEBUG,
        'rfid_card_length': getattr(settings, 'RFID_CARD_LENGTH', 10),
    })


# === Перемещения ===

class RelocationListView(ListView):
    model = Relocation
    template_name = 'core/relocations/relocations_list.html'
    context_object_name = 'relocations'

    def get_queryset(self):
        return Relocation.objects.select_related('instrument').order_by('-date')


# === Создание перемещения ===
class RelocationCreateView(StorekeeperRequiredMixin, CreateView):
    model = Relocation
    form_class = RelocationForm
    template_name = 'core/relocations/relocations_form.html'
    success_url = reverse_lazy('core:relocation_list')

    def get_initial(self):
        initial = super().get_initial()
        instrument_id = self.request.GET.get('instrument')
        if instrument_id:
            initial['instrument'] = instrument_id
        return initial

    # === Пометка сломанным ===


@login_required
@require_POST
def mark_as_broken(request, pk):
    instrument = get_object_or_404(Instrument, pk=pk)

    if not is_storekeeper_or_admin(request.user):
        messages.error(request, "У вас нет прав на изменение статуса.")
        return redirect('core:instrument_list')

    if instrument.status not in (Instrument.STATUS_IN_USE, Instrument.STATUS_RELOCATED):
        messages.error(request, "Пометить сломанным можно только инструмент «В работе» или «Перемещён».")
        return redirect('core:instrument_detail', pk=instrument.pk)

    instrument.status = Instrument.STATUS_BROKEN
    instrument.assigned_to = None
    instrument.save(update_fields=['status', 'assigned_to'])
    messages.success(request, f'Инструмент "{instrument.name}" отмечен как сломанный.')
    return redirect('core:instrument_list')


# === Возврат на склад из ремонта ===

@login_required
def return_from_repair(request, pk):
    instrument = get_object_or_404(Instrument, pk=pk)

    if not is_storekeeper_or_admin(request.user):
        messages.error(request, "У вас нет прав на возврат из ремонта.")
        return redirect('core:instrument_list')

    if instrument.status != Instrument.STATUS_IN_REPAIR:
        messages.error(request, "Этот инструмент не находится в ремонте.")
        return redirect('core:instrument_list')

    if request.method == 'POST':
        raw_date = request.POST.get('date_of_receipt_from_repair', '').strip()
        raw_cost = request.POST.get('repair_cost', '').strip()

        try:
            date_of_receipt = date.fromisoformat(raw_date)
        except (ValueError, TypeError):
            messages.error(request, "Некорректная дата возврата.")
            return redirect('core:instrument_list')

        repair_cost = None
        if raw_cost:
            try:
                repair_cost = Decimal(raw_cost)
                if repair_cost < 0:
                    raise InvalidOperation
            except InvalidOperation:
                messages.error(request, "Некорректная стоимость ремонта.")
                return redirect('core:instrument_list')

        repair = Repair.objects.filter(instrument=instrument, date_of_receipt_from_repair__isnull=True).order_by('-date_of_delivery_for_repair').first()

        if not repair:
            messages.warning(request, "Не найден активный ремонт для этого инструмента.")
            return redirect('core:instrument_list')

        if date_of_receipt < repair.date_of_delivery_for_repair:
            messages.error(request, "Дата возврата не может быть раньше даты сдачи в ремонт.")
            return redirect('core:instrument_list')

        with transaction.atomic():
            repair.date_of_receipt_from_repair = date_of_receipt
            if repair_cost is not None:
                repair.repair_cost = repair_cost
            # Сигнал update_instrument_status_on_repair автоматически переведёт инструмент в STATUS_IN_USE
            repair.save(update_fields=['date_of_receipt_from_repair', 'repair_cost'])

        messages.success(request, f'Инструмент "{instrument.name}" возвращён из ремонта.')
    return redirect('core:instrument_list')


# === Возврат на склад из перемещения ===

@login_required
def return_from_relocation(request, pk):
    instrument = get_object_or_404(Instrument, pk=pk)

    if not is_storekeeper_or_admin(request.user):
        messages.error(request, "У вас нет прав на возврат инструмента на склад.")
        return redirect('core:instrument_list')

    if instrument.status != Instrument.STATUS_RELOCATED:
        messages.error(request, "Этот инструмент не числится перемещённым.")
        return redirect('core:instrument_list')

    if request.method == 'POST':
        relocation = Relocation.objects.filter(instrument=instrument, return_at__isnull=True).order_by('-date', '-id').first()

        if relocation:
            relocation.return_at = timezone.now().date()
            # Сигнал update_instrument_status_on_relocation автоматически переведёт инструмент в STATUS_IN_USE
            relocation.save(update_fields=['return_at'])
        else:
            instrument.status = Instrument.STATUS_IN_USE
            instrument.save(update_fields=['status'])

        messages.success(request, f'Инструмент "{instrument.name}" возвращён на склад.')

    return redirect('core:instrument_list')


# ========== БЭКАП (PostgreSQL) ==========

@user_passes_test(is_storekeeper_or_admin)
def backup_view(request):
    """Создание бэкапа только базы данных PostgreSQL"""
    if request.method == 'POST':
        timestamp = datetime.now().strftime('%Y-%m-%d_%H-%M-%S')
        backup_filename = f"db_backup_{timestamp}.dump"

        backup_dir = Path(settings.BACKUP_ROOT)
        backup_dir.mkdir(parents=True, exist_ok=True)
        backup_path = backup_dir / backup_filename

        pg_dump_path = r"C:\Program Files\PostgreSQL\18\bin\pg_dump.exe"
        if not Path(pg_dump_path).exists():
            pg_dump_path = "pg_dump"

        try:
            env = os.environ.copy()
            env['PGPASSWORD'] = settings.DATABASES['default']['PASSWORD']

            command = [pg_dump_path, "-h", settings.DATABASES['default']['HOST'], "-p", str(settings.DATABASES['default']['PORT']), "-U", settings.DATABASES['default']['USER'], "-F", "c", "-f",
                       str(backup_path), settings.DATABASES['default']['NAME']]

            subprocess.run(command, env=env, check=True)

            messages.success(request, f'Бэкап базы данных успешно создан: {backup_filename}')
            return FileResponse(open(backup_path, 'rb'), as_attachment=True, filename=backup_filename)

        except subprocess.CalledProcessError as e:
            messages.error(request, f'Ошибка при создании дампа БД: {str(e)}')
            return redirect('core:backup_view')
        except Exception as e:
            messages.error(request, f'Ошибка при создании бэкапа: {str(e)}')
            return redirect('core:backup_view')

    backups = []
    backup_dir = Path(settings.BACKUP_ROOT)
    if backup_dir.exists():
        for f in backup_dir.glob('*.dump'):
            backups.append(f.name)
    backups.sort(reverse=True)

    return render(request, 'core/backup.html', {'backups': backups})


@user_passes_test(is_storekeeper_or_admin)
def backup_download(request, filename: str):
    """Скачивание ранее созданного бэкапа"""
    if not filename.startswith("db_backup_") or not filename.endswith(".dump"):
        raise Http404

    root = Path(settings.BACKUP_ROOT).resolve()
    target = (root / filename).resolve()

    if root not in target.parents or not target.is_file():
        raise Http404

    return FileResponse(open(target, "rb"), as_attachment=True, filename=target.name, content_type="application/octet-stream", )


@login_required
def restore_view(request):
    """Восстановление из загруженного дампа базы (PostgreSQL) — администрация и суперпользователь"""
    if not is_admin_or_superuser(request.user):
        messages.error(request, "У вас нет прав на восстановление базы данных. Действие доступно только администрации.")
        return redirect('core:backup_view')

    if request.method == 'POST' and request.FILES.get('backup_file'):
        uploaded_file = request.FILES['backup_file']

        if not uploaded_file.name.endswith('.dump'):
            messages.error(request, 'Файл должен быть в формате .dump')
            return redirect('core:backup_view')

        backup_dir = Path(settings.BACKUP_ROOT)
        backup_dir.mkdir(parents=True, exist_ok=True)
        temp_dump_path = backup_dir / 'temp_restore.dump'

        try:
            with open(temp_dump_path, 'wb+') as destination:
                for chunk in uploaded_file.chunks():
                    destination.write(chunk)

            pg_restore_path = r"C:\Program Files\PostgreSQL\18\bin\pg_restore.exe"
            if not Path(pg_restore_path).exists():
                pg_restore_path = "pg_restore"

            env = os.environ.copy()
            env['PGPASSWORD'] = settings.DATABASES['default']['PASSWORD']

            command = [pg_restore_path, "-h", settings.DATABASES['default']['HOST'], "-p", str(settings.DATABASES['default']['PORT']), "-U", settings.DATABASES['default']['USER'], "-d",
                       settings.DATABASES['default']['NAME'], "--clean", "--if-exists", str(temp_dump_path)]

            subprocess.run(command, env=env, check=True)
            temp_dump_path.unlink()

            messages.success(request, 'База данных успешно восстановлена. Перезапустите сервер.')
            return redirect('core:instrument_list')

        except subprocess.CalledProcessError as e:
            messages.error(request, f'Ошибка при восстановлении БД: {str(e)}')
            if temp_dump_path.exists():
                temp_dump_path.unlink()
            return redirect('core:backup_view')
        except Exception as e:
            messages.error(request, f'Ошибка при восстановлении: {str(e)}')
            if temp_dump_path.exists():
                temp_dump_path.unlink()
            return redirect('core:backup_view')

    return redirect('core:backup_view')


# ========== СИНХРОНИЗАЦИЯ С TIMECONTROL ==========

@user_passes_test(is_storekeeper_or_admin)
def sync_timecontrol_view(request):
    if request.method == 'POST':
        stats = sync_users_from_timecontrol()

        if stats.get('conflicts'):
            for msg in stats['conflicts']:
                messages.warning(request, msg)

        if stats.get('errors'):
            for err in stats['errors']:
                messages.error(request, err)

        messages.success(request, f"Синхронизация завершена. Создано: {stats.get('created', 0)}, "
                                  f"Обновлено: {stats.get('updated', 0)}, "
                                  f"Удалено: {stats.get('deleted', 0)}. "
                                  f"Всего обработано: {stats.get('total_processed', 0)}.")

        if stats.get('deleted_users'):
            kept_str = ", ".join(stats['deleted_users'])
            messages.warning(request, f"ВНИМАНИЕ: В базе найдены пользователи, которых нет в TimeControl: {kept_str}. "
                                      f"Они НЕ БЫЛИ УДАЛЕНЫ. Проверьте их вручную.")

        return redirect('core:sync_timecontrol')

    return render(request, 'core/sync_timecontrol.html')


@staff_member_required
def duplicate_cards_view(request):
    duplicate_cards = (User.objects.exclude(rfid_card__isnull=True).exclude(rfid_card='').values('rfid_card').annotate(count=Count('id')).filter(count__gt=1).order_by('-count'))

    results = []
    for item in duplicate_cards:
        users = User.objects.filter(rfid_card=item['rfid_card']).values('id', 'username', 'last_name', 'first_name', 'is_active')
        results.append({'card': item['rfid_card'], 'count': item['count'], 'users': users})

    return render(request, 'core/duplicate_cards.html', {'results': results})


@login_required
def consumable_list(request):
    if not is_storekeeper_or_admin(request.user):
        messages.error(request, 'У вас нет прав для просмотра раздела расходников.')
        return redirect('core:instrument_list')

    # Автоматически списываем расходники, у которых истёк срок службы
    ConsumableIssue.objects.filter(is_written_off=False, write_off_at__lte=timezone.now(), ).update(is_written_off=True)

    query = request.GET.get('q', '').strip()
    consumables_qs = Consumables.objects.all().order_by('name')
    if query:
        consumables_qs = consumables_qs.filter(name__icontains=query)

    # Пагинация списка расходников (15 позиций на страницу)
    paginator = Paginator(consumables_qs, 15)
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)

    # Последние 5 операций выдачи и списания
    recent_issues = (ConsumableIssue.objects.select_related('consumable', 'user', 'issued_by').order_by('-issued_at')[:5])

    return render(request, 'core/consumables/consumable_list.html', {'consumables': page_obj, 'page_obj': page_obj, 'recent_issues': recent_issues, 'search_query': query, })


@login_required
def consumable_create(request):
    if not is_storekeeper_or_admin(request.user):
        messages.error(request, 'У вас нет прав для добавления расходников.')
        return redirect('core:instrument_list')

    if request.method == 'POST':
        name = request.POST.get('name', '').strip()
        price_raw = request.POST.get('price', '0').replace(',', '.').strip()
        quantity_raw = request.POST.get('quantity', '0').strip()
        min_quantity_raw = request.POST.get('min_quantity', '0').strip()
        service_life_raw = request.POST.get('service_life_months', '').strip()

        if not name:
            messages.error(request, 'Укажите наименование расходника.')
            return redirect('core:consumable_list')

        try:
            price = Decimal(price_raw)
            quantity = int(quantity_raw)
            min_quantity = int(min_quantity_raw)
            if price < 0 or quantity < 0 or min_quantity < 0:
                raise ValueError
        except (InvalidOperation, ValueError):
            messages.error(request, 'Некорректно указаны цена или количество.')
            return redirect('core:consumable_list')

        service_life_months = None
        if service_life_raw:
            try:
                val = int(service_life_raw)
                if val < 0:
                    raise ValueError
                service_life_months = val if val > 0 else None
            except ValueError:
                messages.error(request, 'Некорректно указан срок службы (в месяцах).')
                return redirect('core:consumable_list')

        Consumables.objects.create(name=name, price=price, quantity=quantity, min_quantity=min_quantity, service_life_months=service_life_months, )
        messages.success(request, f'Расходник «{name}» оприходован на склад ({quantity} шт. по {price} ₽).')
    return redirect('core:consumable_list')


@login_required
def consumable_restock(request, pk):
    if not is_storekeeper_or_admin(request.user):
        messages.error(request, 'У вас нет прав для оприходования расходников.')
        return redirect('core:instrument_list')

    consumable = get_object_or_404(Consumables, pk=pk)
    if request.method == 'POST':
        try:
            add_qty = int(request.POST.get('add_quantity', '0'))
            if add_qty <= 0:
                raise ValueError
        except ValueError:
            messages.error(request, 'Укажите корректное положительное количество для прихода.')
            return redirect('core:consumable_list')

        Consumables.objects.filter(pk=consumable.pk).update(quantity=F('quantity') + add_qty)
        messages.success(request, f'Остаток «{consumable.name}» увеличен на {add_qty} шт.')
    return redirect('core:consumable_list')


@login_required
def consumable_issue(request):
    if not is_storekeeper_or_admin(request.user):
        messages.error(request, 'У вас нет прав для выдачи расходников.')
        return redirect('core:instrument_list')

    available_consumables = Consumables.objects.filter(quantity__gt=0).order_by('name')
    preselected_id = request.GET.get('consumable', '')

    if request.method == 'POST':
        consumable_id = request.POST.get('consumable_id')
        rfid = request.POST.get('rfid_card', '').strip()
        try:
            qty = int(request.POST.get('quantity', '1'))
            if qty <= 0:
                raise ValueError
        except ValueError:
            messages.error(request, 'Некорректное количество.')
            return redirect('core:consumable_issue')

        if not consumable_id or not rfid:
            messages.error(request, 'Выберите расходник, укажите количество и приложите карту сотрудника.')
            return redirect('core:consumable_issue')

        stripped_rfid = rfid.lstrip('0')
        padded_rfid = rfid.zfill(getattr(settings, 'RFID_CARD_LENGTH', 10))
        employee = User.objects.filter(Q(rfid_card=rfid) | Q(rfid_card=stripped_rfid) | Q(rfid_card=padded_rfid), is_active=True, ).first()

        if not employee:
            messages.error(request, f'Сотрудник с картой {rfid} не найден или неактивен.')
            return redirect(f"{reverse('core:consumable_issue')}?consumable={consumable_id}")

        with transaction.atomic():
            consumable = Consumables.objects.select_for_update().filter(pk=consumable_id).first()
            if not consumable:
                messages.error(request, 'Выбранный расходник не найден.')
                return redirect('core:consumable_issue')

            if consumable.quantity < qty:
                messages.error(request, f'Недостаточно на складе: «{consumable.name}» осталось {consumable.quantity} шт. (запрошено {qty} шт.).')
                return redirect(f"{reverse('core:consumable_issue')}?consumable={consumable.pk}")

            consumable.quantity -= qty
            consumable.save(update_fields=['quantity'])

            issue = ConsumableIssue.objects.create(consumable=consumable, user=employee, quantity=qty, issued_by=request.user, )

        emp_name = f"{employee.last_name} {employee.first_name}".strip() or employee.username
        if issue.is_written_off:
            msg = f'Выдано и списано: «{consumable.name}» ({qty} шт. на сумму {consumable.price * qty} ₽) → {emp_name}.'
        else:
            write_off_str = issue.write_off_at.strftime('%d.%m.%Y') if issue.write_off_at else ''
            msg = (f'Выдано в эксплуатацию до {write_off_str}: «{consumable.name}» '
                   f'({qty} шт. на сумму {consumable.price * qty} ₽) → {emp_name}.')
        messages.success(request, msg)
        return redirect('core:consumable_issue')

    return render(request, 'core/consumables/consumable_issue.html',
                  {'available_consumables': available_consumables, 'preselected_id': preselected_id, 'debug': settings.DEBUG, 'rfid_card_length': getattr(settings, 'RFID_CARD_LENGTH', 10), })


@login_required
def employee_active_items_api(request):
    if not is_storekeeper_or_admin(request.user):
        return JsonResponse({'error': 'Нет прав доступа'}, status=403)

    # Обновляем автосписание перед формированием списка
    ConsumableIssue.objects.filter(is_written_off=False, write_off_at__lte=timezone.now(), ).update(is_written_off=True)

    rfid = request.GET.get('rfid', '').strip()
    user_id = request.GET.get('user_id', '').strip()

    employee = None
    if user_id:
        employee = User.objects.filter(pk=user_id, is_active=True).first()
    elif rfid:
        stripped_rfid = rfid.lstrip('0')
        padded_rfid = rfid.zfill(getattr(settings, 'RFID_CARD_LENGTH', 10))
        employee = User.objects.filter(Q(rfid_card=rfid) | Q(rfid_card=stripped_rfid) | Q(rfid_card=padded_rfid), is_active=True, ).first()
    else:
        return JsonResponse({'error': 'Приложите карту сотрудника'}, status=400)

    if not employee:
        return JsonResponse({'error': f'Сотрудник с картой {rfid} не найден или неактивен.'}, status=404)

    instruments_qs = (Instrument.objects.filter(assigned_to=employee, is_deleted=False).exclude(status=Instrument.STATUS_WRITTEN_OFF).select_related('category').order_by('name'))

    instruments_data = [{'inv_number': inst.inventory_N, 'name': inst.name, 'category': inst.category.name if inst.category else '—', 'status': inst.get_status_display(),
                         'price': float(inst.price) if inst.price is not None else 0.0, } for inst in instruments_qs]

    consumables_qs = (ConsumableIssue.objects.filter(user=employee, is_written_off=False).select_related('consumable').order_by('write_off_at'))

    consumables_data = [
        {
            'id': item.pk,
            'name': item.consumable.name,
            'quantity': item.quantity,
            'price': float(item.unit_price),
            'total_price': float(item.total_price),
            'issued_at': item.issued_at.strftime('%d.%m.%Y'),
            'write_off_at': item.write_off_at.strftime('%d.%m.%Y') if item.write_off_at else '—',
        }
        for item in consumables_qs
    ]

    emp_name = f"{employee.last_name} {employee.first_name}".strip() or employee.username
    if employee.position:
        emp_name += f" ({employee.position})"

    return JsonResponse({'employee': emp_name, 'instruments': instruments_data, 'consumables': consumables_data, })


@login_required
@require_POST
def write_off_consumable_issue_api(request, pk):
    if not is_admin_or_superuser(request.user):
        return JsonResponse({'error': 'Нет прав доступа'}, status=403)

    issue = get_object_or_404(ConsumableIssue, pk=pk)
    if issue.is_written_off:
        return JsonResponse({'error': 'Эта позиция уже списана.'}, status=400)

    issue.is_written_off = True
    issue.write_off_at = timezone.now()
    issue.save(update_fields=['is_written_off', 'write_off_at'])

    return JsonResponse({'ok': True})


@login_required
def employee_active_items_api(request):
    if not is_storekeeper_or_admin(request.user):
        return JsonResponse({'error': 'Нет прав доступа'}, status=403)

    # Автоматически списываем расходники с истёкшим сроком службы
    ConsumableIssue.objects.filter(
        is_written_off=False,
        write_off_at__lte=timezone.now(),
    ).update(is_written_off=True)

    rfid = request.GET.get('rfid', '').strip()
    user_id = request.GET.get('user_id', '').strip()

    employee = None
    if user_id:
        employee = User.objects.filter(pk=user_id, is_active=True).first()
    elif rfid:
        stripped_rfid = rfid.lstrip('0')
        padded_rfid = rfid.zfill(getattr(settings, 'RFID_CARD_LENGTH', 10))
        employee = User.objects.filter(
            Q(rfid_card=rfid) | Q(rfid_card=stripped_rfid) | Q(rfid_card=padded_rfid),
            is_active=True,
        ).first()
    else:
        return JsonResponse({'error': 'Приложите карту сотрудника'}, status=400)

    if not employee:
        return JsonResponse({'error': f'Сотрудник с картой {rfid} не найден или неактивен.'}, status=404)

    instruments_qs = (
        Instrument.objects
        .filter(assigned_to=employee, is_deleted=False)
        .exclude(status=Instrument.STATUS_WRITTEN_OFF)
        .select_related('category')
        .order_by('name')
    )

    instruments_data = [
        {
            'inv_number': inst.inventory_N,
            'name': inst.name,
            'category': inst.category.name if inst.category else '—',
            'status': inst.get_status_display(),
            'price': float(inst.price) if inst.price is not None else 0.0,
        }
        for inst in instruments_qs
    ]

    consumables_qs = (
        ConsumableIssue.objects
        .filter(user=employee, is_written_off=False)
        .select_related('consumable')
        .order_by('write_off_at')
    )

    consumables_data = [
        {
            'id': item.id,
            'name': item.consumable.name,
            'quantity': item.quantity,
            'price': float(item.consumable.price),
            'total_price': float(item.total_price),
            'issued_at': item.issued_at.strftime('%d.%m.%Y'),
            'write_off_at': item.write_off_at.strftime('%d.%m.%Y') if item.write_off_at else '—',
        }
        for item in consumables_qs
    ]

    emp_name = f"{employee.last_name} {employee.first_name}".strip() or employee.username
    if employee.position:
        emp_name += f" ({employee.position})"

    return JsonResponse({
        'employee': emp_name,
        'instruments': instruments_data,
        'consumables': consumables_data,
    })


@login_required
@require_POST
def consumable_issue_write_off(request, pk):
    if not is_storekeeper_or_admin(request.user):
        return JsonResponse({'error': 'Нет прав доступа'}, status=403)

    issue = get_object_or_404(ConsumableIssue, pk=pk)
    if issue.is_written_off:
        return JsonResponse({'error': 'Этот расходник уже списан.'}, status=400)

    issue.is_written_off = True
    issue.write_off_at = timezone.now()
    issue.save(update_fields=['is_written_off', 'write_off_at'])

    return JsonResponse({'status': 'ok'})

