from django.urls import path
from . import views

app_name = 'core'

urlpatterns = [
    # Инструменты
    path('', views.InstrumentListView.as_view(), name='instrument_list'),
    path('instruments/create/', views.InstrumentCreateView.as_view(), name='instrument_create'),
    path('instruments/<int:pk>/', views.InstrumentDetailView.as_view(), name='instrument_detail'),
    path('instruments/<int:pk>/update/', views.InstrumentUpdateView.as_view(), name='instrument_update'),
    path('instruments/<int:pk>/delete/', views.InstrumentDeleteView.as_view(), name='instrument_delete'),
    path('api/search-instruments/', views.search_instruments, name='search_instruments'),
    path('instruments/<int:pk>/write-off/', views.write_off_instrument, name='instrument_write_off'),
    path('instruments/<int:pk>/mark-broken/', views.mark_as_broken, name='instrument_mark_broken'),
    path('issue/', views.issue_instrument, name='issue_instrument'),
    path('return/', views.return_instrument, name='return_instrument'),

    # Ремонтники
    path('repairers/', views.RepairerListView.as_view(), name='repairer_list'),
    path('repairers/create/', views.RepairerCreateView.as_view(), name='repairer_create'),

    # Ремонты
    path('repairs/', views.RepairListView.as_view(), name='repair_list'),
    path('repairs/create/', views.RepairCreateView.as_view(), name='repair_create'),
    path('instruments/<int:pk>/return-from-repair/', views.return_from_repair, name='instrument_return_from_repair'),

    # Перемещения
    path('relocations/', views.RelocationListView.as_view(), name='relocation_list'),
    path('relocations/create/', views.RelocationCreateView.as_view(), name='relocation_create'),
    path('instruments/<int:pk>/return-from-relocation/', views.return_from_relocation,
         name='instrument_return_from_relocation'),

    # Бэкапы
    path("backup/", views.backup_view, name="backup_view"),
    path("backup/download/<str:filename>/", views.backup_download, name="backup_download"),
    path("backup/restore/", views.restore_view, name="restore_view"),

    # Синхронизация и проверка карт
    path('sync-timecontrol/', views.sync_timecontrol_view, name='sync_timecontrol'),
    path('duplicate-cards/', views.duplicate_cards_view, name='duplicate_cards'),

    # Расходники
    path('consumables/', views.consumable_list, name='consumable_list'),
    path('consumables/create/', views.consumable_create, name='consumable_create'),
    path('consumables/<int:pk>/restock/', views.consumable_restock, name='consumable_restock'),
    path('consumables/issue/', views.consumable_issue, name='consumable_issue'),
    path('api/employee-active-items/', views.employee_active_items_api, name='employee_active_items_api'),
    path('api/consumable-issues/<int:pk>/write-off/', views.write_off_consumable_issue_api, name='write_off_consumable_issue_api'),
    path('api/employee-active-items/', views.employee_active_items_api, name='employee_active_items_api'),
    path('consumables/issue/<int:pk>/write-off/', views.consumable_issue_write_off, name='consumable_issue_write_off'),
]
