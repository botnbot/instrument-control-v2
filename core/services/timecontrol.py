import requests
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.db import IntegrityError, transaction

User = get_user_model()


def _parse_uid(uid_raw) -> int:
    """Преобразует UID в число для корректного сравнения новизны записей."""
    try:
        return int(str(uid_raw).strip())
    except (ValueError, TypeError):
        return 0


def sync_users_from_timecontrol(force_overwrite=False):
    url = f"{settings.TIMECONTROL_URL}/persons"
    auth = (settings.TIMECONTROL_USER, settings.TIMECONTROL_PASSWORD)

    stats = {
        'created': 0,
        'updated': 0,
        'errors': [],
        'conflicts': [],
        'total_processed': 0,
    }

    try:
        response = requests.get(url, auth=auth, timeout=15)
        response.raise_for_status()
        persons = response.json().get('data', [])

        # --- ЭТАП 1: Определяем актуального владельца для каждой RFID-карты ---
        # Приоритет: активный сотрудник (ISLOCKED != '1') с максимальным (новым) UID
        card_winners = {}
        valid_persons = []

        for person in persons:
            uid_raw = person.get('UID')
            fullname = (person.get('FULLNAME') or '').strip()
            if not uid_raw or not fullname:
                continue

            uid_str = str(uid_raw).strip()
            uid_num = _parse_uid(uid_str)
            is_locked = person.get('ISLOCKED') == '1'
            rfid_card = (person.get('SHEDCARDKEY') or '').strip()

            valid_persons.append(person)

            if rfid_card and not is_locked:
                current_winner = card_winners.get(rfid_card)
                if current_winner is None or uid_num > current_winner['uid_num']:
                    card_winners[rfid_card] = {
                        'uid_str': uid_str,
                        'uid_num': uid_num,
                        'fullname': fullname,
                    }

        # Сортируем от меньшего UID к большему, чтобы свежие записи обрабатывались последними
        valid_persons.sort(key=lambda p: _parse_uid(p.get('UID')))

        # --- ЭТАП 2: Создание и обновление записей в БД ---
        for person in valid_persons:
            uid = str(person.get('UID')).strip()
            tabnum = (person.get('TABNUM') or '').strip()
            fullname = (person.get('FULLNAME') or '').strip()
            is_locked = person.get('ISLOCKED') == '1'
            raw_rfid = (person.get('SHEDCARDKEY') or '').strip()
            position = (person.get('DOLJNAME') or '').strip()
            department = (person.get('DEPNAME') or '').strip()

            stats['total_processed'] += 1

            # Определяем, имеет ли эта запись право на карту
            winner = card_winners.get(raw_rfid) if raw_rfid else None
            if not raw_rfid or is_locked or (winner and winner['uid_str'] != uid):
                assigned_rfid = None
                if raw_rfid and not is_locked and winner and winner['uid_str'] != uid:
                    stats['conflicts'].append(
                        f"Дубль карты {raw_rfid} у {fullname} (устаревший UID: {uid}) проигнорирован "
                        f"в пользу актуальной записи {winner['fullname']} (UID: {winner['uid_str']})."
                    )
            else:
                assigned_rfid = raw_rfid

            try:
                existing_user = User.objects.filter(username=uid).first()

                # Не создаём в базе новых пользователей, которые уже уволены в TimeControl
                if not existing_user and is_locked:
                    continue

                with transaction.atomic():
                    # Если карта должна принадлежать этому актуальному UID, но в БД она
                    # ещё числится за старым дублем — освобождаем её у старой записи
                    if assigned_rfid:
                        stale_holders = User.objects.filter(rfid_card=assigned_rfid).exclude(username=uid)
                        for stale in stale_holders:
                            stats['conflicts'].append(
                                f"Карта {assigned_rfid} перенесена со старого профиля "
                                f"{stale.last_name} {stale.first_name} (UID: {stale.username}) "
                                f"на {fullname} (UID: {uid})."
                            )
                            stale.rfid_card = None
                            stale.save(update_fields=['rfid_card'])

                    if existing_user:
                        user = existing_user
                        created = False
                    else:
                        user = User(username=uid, email=None)
                        created = True

                    parts = fullname.split()
                    user.last_name = parts[0] if len(parts) > 0 else ''
                    user.first_name = parts[1] if len(parts) > 1 else ''
                    user.is_active = not is_locked
                    user.tabnum = tabnum
                    user.position = position
                    user.department = department
                    user.rfid_card = assigned_rfid
                    user.save()

                    # Автоматическое добавление в группу "Кладовщики"
                    if not is_locked and position and "кладовщик" in position.lower():
                        group, _ = Group.objects.get_or_create(name='Кладовщики')
                        user.groups.add(group)

                if created:
                    stats['created'] += 1
                else:
                    stats['updated'] += 1

            except IntegrityError:
                stats['errors'].append(
                    f"Пользователь {fullname} (UID: {uid}): конфликт уникальности карты {assigned_rfid}."
                )
            except Exception as e:
                stats['errors'].append(f"Ошибка при обработке {fullname} (UID: {uid}): {str(e)}")

    except requests.exceptions.RequestException as e:
        stats['errors'].append(f"Ошибка подключения к TimeControl: {str(e)}")
    except Exception as e:
        stats['errors'].append(f"Ошибка обработки данных: {str(e)}")

    return stats
