# Generated manually - persist agreed sale price per remito line

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('erp', '0025_employeeaccountsale_last_price_update_and_more'),
    ]

    operations = [
        migrations.AddField(
            model_name='detalleremito',
            name='pvp_final',
            field=models.DecimalField(blank=True, decimal_places=2, help_text='Precio de venta fijado en "Ajustar precios"; al procesar pisa el recalculo por margen', max_digits=9, null=True, verbose_name='PVP final acordado'),
        ),
    ]
