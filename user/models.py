from django.contrib.auth.models import AbstractUser, UserManager
from django.db import models


class User(AbstractUser):

    username = models.CharField(
        max_length=20,
        unique=True,
        blank=True,
        null=True,
        verbose_name="Имя пользователя"
)


    rfid_card = models.CharField(
        max_length=20,
        unique=True,
        blank=True,
        null=True,
        verbose_name="Номер карты"
)

#     email = models.EmailField(
#         max_length=50,
#         unique=True,
#         blank=True,
#         null=True,
#         verbose_name="E-mail"
# )

    tabnum = models.CharField(
        max_length=50,
        blank=True,
        null=True,
        verbose_name="Табельный номер",
)

    is_active = models.BooleanField(
        default=True,

)

    password = models.CharField(
        blank=True,
        null=True,
        verbose_name='Пароль',
)

    department = models.CharField(
        max_length=150,
        blank=True,
        null=True,
        verbose_name="Отдел",
    )

    position = models.CharField(
        blank=True,
        null=True,
        max_length=150,
        verbose_name="Должность"
)

    REQUIRED_FIELDS = ['first_name', 'last_name']


    def __str__(self):
        return f'{self.first_name} {self.last_name}'

    @property
    def consumables(self):
        from django.db.models import Sum
        from django.utils import timezone
        items = (
            self.issued_consumables
            .filter(is_written_off=False, write_off_at__gt=timezone.now())
            .values('consumable__name')
            .annotate(total_qty=Sum('quantity'))
            .order_by('consumable__name')
        )
        return {item['consumable__name']: item['total_qty'] for item in items}


objects = UserManager()