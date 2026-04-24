# apps/gestion_asistencia_justificacion/aprendiz/views.py

from django.shortcuts import render, redirect
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import OuterRef, Exists
from datetime import date
from django.conf import settings
from collections import defaultdict
from django.db.models import Exists, OuterRef, Count, Q
import os
from apps.reporte_monitoreo.coordinador.models import AsistenciaAmbiente, Competencia, Justificacion


@login_required
@login_required
def consultar_asistencia(request):
    """Vista para que el aprendiz consulte sus asistencias"""
    competencias = Competencia.objects.all()

    # ========== 1. OBTENER TODAS LAS ASISTENCIAS (sin filtros) ==========
    todas_asistencias = AsistenciaAmbiente.objects.filter(
        id_usuario=request.user
    ).select_related('id_competencia', 'id_instructor').annotate(
        tiene_justificacion_aprobada=Exists(
            Justificacion.objects.filter(
                id_asistencia_ambiente=OuterRef('id_asistencia_ambiente'),
                estado='Aprobado'
            )
        )
    )

    # ========== 2. DETECTAR 3 DÍAS CONSECUTIVOS SIN ASISTENCIA ==========
    tiene_3_inasistencias = False
    
    # Agrupar por día
    asistencias_por_dia = defaultdict(list)
    
    for asistencia in todas_asistencias:
        fecha = asistencia.fecha
        asistencias_por_dia[fecha].append(asistencia)
    
    # Determinar qué días fueron inasistencias COMPLETAS
    dias_inasistencia_completa = []
    
    for fecha, asistencias_dia in asistencias_por_dia.items():
        # Verificar si tuvo ALGUNA asistencia o retardo ese día
        tuvo_asistencia = any(
            a.estado_asistencia in ['Asistio', 'Retardo'] 
            for a in asistencias_dia
        )
        
        # Verificar si tiene al menos una inasistencia sin justificar
        tiene_inasistencia_sin_justificar = any(
            a.estado_asistencia == 'Inasistio' and not a.tiene_justificacion_aprobada
            for a in asistencias_dia
        )
        
        # Es inasistencia completa si NO tuvo asistencia/retardo Y tiene inasistencia sin justificar
        if not tuvo_asistencia and tiene_inasistencia_sin_justificar:
            dias_inasistencia_completa.append(fecha)
    
    # Ordenar fechas y contar consecutivas
    dias_inasistencia_completa.sort(reverse=True)
    
    contador_consecutivas = 0
    fecha_anterior = None
    
    for fecha in dias_inasistencia_completa:
        if fecha_anterior is None:
            contador_consecutivas = 1
        else:
            diferencia = (fecha_anterior - fecha).days
            if diferencia == 1:
                contador_consecutivas += 1
            else:
                break
        
        if contador_consecutivas >= 3:
            tiene_3_inasistencias = True
            break
        
        fecha_anterior = fecha

    # ========== 3. DETECTAR 5 DÍAS NO CONSECUTIVOS (TOTAL) ==========
    # Contar el total de días de inasistencia completa (sin importar si son consecutivos)
    total_dias_inasistencia = len(dias_inasistencia_completa)
    
    # La alerta se muestra si tiene 5 o más días de inasistencia NO justificada
    tiene_5_inasistencias = total_dias_inasistencia >= 5

    # ========== 4. APLICAR FILTROS PARA LA TABLA ==========
    asistencias_filtradas = todas_asistencias
    
    competencia_id = request.GET.get('competencia')
    fecha = request.GET.get('fecha')

    if competencia_id and competencia_id.strip():
        asistencias_filtradas = asistencias_filtradas.filter(id_competencia_id=competencia_id)
    if fecha:
        asistencias_filtradas = asistencias_filtradas.filter(fecha=fecha)

    # ========== 5. RENDERIZAR ==========
    return render(request, 'consultar_asistencia.html', {
        'usuario': request.user,
        'asistencias': asistencias_filtradas,
        'competencias': competencias,
        'tiene_3_inasistencias': tiene_3_inasistencias,
        'tiene_5_inasistencias': tiene_5_inasistencias,  # 👈 Nueva variable
        'total_dias_inasistencia': total_dias_inasistencia  # Opcional: para mostrar el conteo
    })


@login_required
def radicar_justificacion(request):
    """Vista para que el aprendiz radique una justificación"""
    competencias = Competencia.objects.all()

    justificadas = Justificacion.objects.filter(
        id_asistencia_ambiente=OuterRef('id_asistencia_ambiente'),
        estado='Aprobado'
    )

    inasistencias = AsistenciaAmbiente.objects.filter(
        id_usuario=request.user,
        estado_asistencia='inasistio'
    ).annotate(
        tiene_justificacion=Exists(justificadas)
    ).filter(
        tiene_justificacion=False
    ).select_related('id_competencia', 'id_instructor')

    hoy = date.today()
    for inasistencia in inasistencias:
        dias_pasados = (hoy - inasistencia.fecha).days
        inasistencia.dias_pasados = dias_pasados

    if request.method == 'POST':
        inasistencias_ids = request.POST.getlist('inasistencias')
        motivo = request.POST.get('motivo')
        soporte = request.FILES.get('soporte')

        if not inasistencias_ids:
            messages.error(request, 'Debe seleccionar al menos una inasistencia')
            return render(request, 'radicar_justificacion.html', {
                'usuario': request.user,
                'competencias': competencias,
                'inasistencias': inasistencias
            })
        
        if not motivo:
            messages.error(request, 'Debe seleccionar un motivo')
            return render(request, 'radicar_justificacion.html', {
                'usuario': request.user,
                'competencias': competencias,
                'inasistencias': inasistencias
            })
        
        if not soporte:
            messages.error(request, 'Debe adjuntar un archivo de soporte')
            return render(request, 'radicar_justificacion.html', {
                'usuario': request.user,
                'competencias': competencias,
                'inasistencias': inasistencias
            })

        justificaciones_creadas = 0
        for asistencia_id in inasistencias_ids:
            try:
                asistencia = AsistenciaAmbiente.objects.get(
                    id_asistencia_ambiente=asistencia_id,
                    id_usuario=request.user
                )

                dias_pasados = (hoy - asistencia.fecha).days
                if dias_pasados > 3:
                    messages.warning(request, f'La inasistencia del {asistencia.fecha} está expirada')
                    continue

                from django.utils import timezone
                from django.core.files.storage import default_storage

                extension = os.path.splitext(soporte.name)[1]
                nombre_archivo = f"justificacion_{request.user.id_usuario}_{timezone.now().strftime('%Y%m%d_%H%M%S')}_{asistencia_id}{extension}"
                
                ruta_completa = os.path.join('justificaciones', nombre_archivo)
                ruta_soporte = default_storage.save(ruta_completa, soporte)

                Justificacion.objects.create(
                    id_asistencia_ambiente=asistencia,
                    motivo=motivo,
                    soporte=ruta_soporte,
                    fecha=date.today(),
                    estado='Pendiente',
                    observaciones=''
                )

                justificaciones_creadas += 1
                print(f"✅ Justificación creada para asistencia ID: {asistencia_id}")
            
            except AsistenciaAmbiente.DoesNotExist:
                messages.error(request, f'Error con la asistencia seleccionada')
            
        if justificaciones_creadas > 0:
            messages.success(request, f'✅ {justificaciones_creadas} justificación(es) enviada(s)')
        else:
            messages.error(request, 'No se pudo enviar ninguna justificación')
            
        return redirect('aprendiz:consultar_asistencia')
    
    return render(request, 'radicar_justificacion.html', {
        'usuario': request.user,
        'competencias': competencias,
        'inasistencias': inasistencias
    })

@login_required
def consultar_justificacion(request):
    """Vista para que el aprendiz consulte sus justificaciones"""
    return render(request, 'consultar_justificacion.html', {
        'usuario': request.user
    })