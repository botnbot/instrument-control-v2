from django.db.models.signals import post_save
from django.dispatch import receiver
from .models import Instrument, Repair, Relocation


def _update_instrument_state(instrument: Instrument, new_status: str, clear_assignee: bool = False) -> None:
    """Точечно обновляет статус инструмента и при необходимости снимает закрепление за сотрудником."""
    if not instrument or instrument.is_deleted or instrument.status == Instrument.STATUS_WRITTEN_OFF:
        return

    fields_to_update = []

    if instrument.status != new_status:
        instrument.status = new_status
        fields_to_update.append('status')

    if clear_assignee and instrument.assigned_to is not None:
        instrument.assigned_to = None
        fields_to_update.append('assigned_to')

    if fields_to_update:
        instrument.save(update_fields=fields_to_update)


@receiver(post_save, sender=Repair)
def update_instrument_status_on_repair(sender, instance, created, **kwargs):
    # Отправлен в ремонт -> статус "В ремонте" и снимаем закрепление за сотрудником
    if created and not instance.date_of_receipt_from_repair:
        _update_instrument_state(instance.instrument, Instrument.STATUS_IN_REPAIR, clear_assignee=True)
    # Возвращён из ремонта -> статус "В работе"
    elif instance.date_of_receipt_from_repair:
        _update_instrument_state(instance.instrument, Instrument.STATUS_IN_USE)


@receiver(post_save, sender=Relocation)
def update_instrument_status_on_relocation(sender, instance, created, **kwargs):
    # Перемещён на объект -> статус "Перемещен" и снимаем закрепление за сотрудником
    if created and not instance.return_at:
        _update_instrument_state(instance.instrument, Instrument.STATUS_RELOCATED, clear_assignee=True)
    # Возвращён на склад -> статус "В работе"
    elif instance.return_at:
        _update_instrument_state(instance.instrument, Instrument.STATUS_IN_USE)