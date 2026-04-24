from django.urls import path
from . import views

app_name = 'coordinador'

urlpatterns = [
    path('inicio/', views.inicio, name='inicio'),
    path('asistencia-ambiente/', views.asistencia_ambiente, name='asistencia_ambiente'),
    path('asistencia-ambiente/exportar/csv/', views.exportar_asistencia_ambiente_csv, name='exportar_asistencia_ambiente_csv'),
    path('asistencia-ambiente/exportar/pdf/', views.exportar_asistencia_ambiente_pdf, name='exportar_asistencia_ambiente_pdf'),
    path('asistencia-sede/', views.asistencia_sede, name='asistencia_sede'),
    path('asistencia-sede/exportar/csv/', views.exportar_asistencia_sede, name='exportar_asistencia_sede'),
    path('asistencia-sede/exportar/pdf/', views.exportar_asistencia_sede_pdf, name='exportar_asistencia_sede_pdf'),
    path('asistencia-sede/vista/', views.asistencia_sede, name='asistencia_sede_vista'),
    path('justificaciones/', views.justificaciones, name='justificaciones'),
    path('justificaciones/<int:id>/', views.detalle_justificacion, name='detalle_justificacion'),
    path('procesar-justificacion/', views.procesar_justificacion, name='procesar_justificacion'),
    path('crear-novedad/', views.crear_novedad, name='crear_novedad'),
    path('reportes/', views.reportes, name='reportes'),
    path('mi-perfil/', views.mi_perfil, name='mi_perfil'),
]