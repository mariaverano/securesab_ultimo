# apps/gestion_asistencia_justificacion/instructor/views.py

from django.shortcuts import render, redirect
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Q, Count
from django.core.paginator import Paginator
from django.db import transaction
from datetime import date
from django.conf import settings

from collections import defaultdict
from django.db.models import Exists, OuterRef
from datetime import date

# Importar modelos desde las apps correctas
from apps.login.models import Usuarios
from apps.reporte_monitoreo.coordinador.models import (
    Ficha, AsistenciaAmbiente, Competencia, 
    Justificacion, Jornada
)

# ==================== FICHAS ====================

@login_required
def fichas_instructor(request):
    """Vista del grid de fichas del instructor"""
    fichas = Ficha.objects.all()
    
    for ficha in fichas:
        ficha.total_aprendices = Usuarios.objects.filter(id_ficha=ficha).count()
        ficha.total_competencias = Competencia.objects.filter(id_programa=ficha.id_programa).count()
    
    return render(request, 'fichas_instructor.html', {
        'fichas': fichas
    })


# ==================== GESTIONAR ASISTENCIA ====================

@login_required
def gestionar_asistencia(request):
    """Vista para gestionar asistencia de aprendices de una ficha específica"""
    ficha_id = request.GET.get('ficha')
    fecha = request.GET.get('fecha', date.today().isoformat())
    
    if not ficha_id:
        messages.error(request, 'Debe seleccionar una ficha')
        return redirect('instructor:fichas_instructor')
    
    try:
        ficha = Ficha.objects.select_related('id_programa', 'id_jornada').get(id_ficha=ficha_id)
        
        aprendices = Usuarios.objects.filter(
            id_ficha=ficha,
            estado__icontains='activo'
        ).order_by('apellido', 'nombre')
        
        competencias = Competencia.objects.filter(id_programa=ficha.id_programa)
        competencia = competencias.first() if competencias.exists() else None

         # ========== CALCULAR INASISTENCIAS PARA CADA APRENDIZ ==========
        for aprendiz in aprendices:
            # Obtener TODAS las asistencias del aprendiz (sin filtros)
            asistencias_aprendiz = AsistenciaAmbiente.objects.filter(
                id_usuario=aprendiz
            ).annotate(
                tiene_justificacion_aprobada=Exists(
                    Justificacion.objects.filter(
                        id_asistencia_ambiente=OuterRef('id_asistencia_ambiente'),
                        estado='Aprobado'
                    )
                )
            )
            
            # Agrupar por día
            asistencias_por_dia = defaultdict(list)
            for a in asistencias_aprendiz:
                asistencias_por_dia[a.fecha].append(a)
            
            # Determinar días de inasistencia COMPLETA
            dias_inasistencia = []
            for fecha_asistencia, asistencias_dia in asistencias_por_dia.items():
                tuvo_asistencia = any(
                    a.estado_asistencia in ['Asistio', 'Retardo'] 
                    for a in asistencias_dia
                )
                tiene_inasistencia_sin_justificar = any(
                    a.estado_asistencia == 'Inasistio' and not a.tiene_justificacion_aprobada
                    for a in asistencias_dia
                )
                if not tuvo_asistencia and tiene_inasistencia_sin_justificar:
                    dias_inasistencia.append(fecha_asistencia)
            
            # Ordenar fechas para contar consecutivas
            dias_inasistencia.sort(reverse=True)
            
            # Detectar 3 consecutivas
            tiene_3_consecutivas = False
            contador = 0
            fecha_anterior = None
            
            for fecha_asistencia in dias_inasistencia:
                if fecha_anterior is None:
                    contador = 1
                else:
                    diferencia = (fecha_anterior - fecha_asistencia).days
                    if diferencia == 1:
                        contador += 1
                    else:
                        contador = 1
                
                if contador >= 3:
                    tiene_3_consecutivas = True
                    break
                
                fecha_anterior = fecha_asistencia
            
            # Asignar atributos al aprendiz
            aprendiz.tiene_3_consecutivas = tiene_3_consecutivas
            aprendiz.total_inasistencias = len(dias_inasistencia)
            aprendiz.tiene_5_inasistencias = len(dias_inasistencia) >= 5
            
            # Obtener asistencia del día actual (para el formulario)
            asistencia = AsistenciaAmbiente.objects.filter(
                id_usuario=aprendiz,
                fecha=fecha,
                id_competencia=competencia
            ).first()
            aprendiz.asistencia = asistencia.estado_asistencia if asistencia else ''
        
        # ========== FIN CÁLCULO ==========
        
        if request.method == 'POST':
            with transaction.atomic():
                registradas = 0
                for aprendiz in aprendices:
                    estado = request.POST.get(f'asistencia_{aprendiz.id_usuario}')
                    if estado:
                        AsistenciaAmbiente.objects.update_or_create(
                            id_usuario=aprendiz,
                            fecha=fecha,
                            id_competencia=competencia,
                            defaults={
                                'estado_asistencia': estado,
                                'id_instructor': request.user,
                            }
                        )
                        registradas += 1
                
                messages.success(request, f'✅ {registradas} asistencias registradas correctamente')
                return redirect(f'{request.path}?ficha={ficha_id}&fecha={fecha}')
        
        for aprendiz in aprendices:
            asistencia = AsistenciaAmbiente.objects.filter(
                id_usuario=aprendiz,
                fecha=fecha,
                id_competencia=competencia
            ).first()
            aprendiz.asistencia = asistencia.estado_asistencia if asistencia else ''
        
        context = {
            'ficha': ficha,
            'aprendices': aprendices,
            'total_aprendices': aprendices.count(),
            'fecha_seleccionada': fecha,
            'competencias': competencias,
            'competencia': competencia,
        }
        
        return render(request, 'gestionar_asistencia.html', context)
        
    except Ficha.DoesNotExist:
        messages.error(request, 'La ficha seleccionada no existe')
        return redirect('instructor:fichas_instructor')


# ==================== ACTUALIZAR APRENDIZ ====================

@login_required
def actualizar_aprendiz(request):
    """Vista para actualizar datos de un aprendiz desde el modal"""
    if request.method == 'POST':
        user_id = request.POST.get('user_id')
        valor = request.POST.get('valor')
        campo = request.POST.get('campo')
        ficha_id = request.POST.get('ficha_id')
        fecha = request.POST.get('fecha')
        
        try:
            usuario = Usuarios.objects.get(id_usuario=user_id)
            
            if campo == 'correo':
                usuario.correo = valor
            elif campo == 'telefono':
                usuario.telefono = valor
            
            usuario.save()
            messages.success(request, f'{campo.capitalize()} actualizado correctamente')
            
        except Usuarios.DoesNotExist:
            messages.error(request, 'Usuario no encontrado')
        except Exception as e:
            messages.error(request, f'Error: {str(e)}')
        
        return redirect(f'/instructor/fichas/gestionar-asistencia/?ficha={ficha_id}&fecha={fecha}')
    
    return redirect('instructor:fichas_instructor')


# ==================== CONSULTAR ASISTENCIAS ====================

@login_required
def consultar_asistenciaI(request):
    """Vista para que el instructor consulte asistencias"""
    ficha_id = request.GET.get('ficha')
    aprendiz_busqueda = request.GET.get('aprendiz')
    competencia_id = request.GET.get('competencia')
    fecha_desde = request.GET.get('fecha_desde')
    fecha_hasta = request.GET.get('fecha_hasta')
    estado = request.GET.get('estado')
    
    fichas = Ficha.objects.all().select_related('id_programa', 'id_jornada')
    ficha_seleccionada_obj = None
    aprendiz_encontrado = None
    total_asistio = total_inasistio = total_retardo = 0
    asistencias = AsistenciaAmbiente.objects.none()
    
    if ficha_id:
        try:
            ficha_seleccionada_obj = Ficha.objects.select_related(
                'id_programa', 'id_jornada'
            ).get(id_ficha=ficha_id)
            
            asistencias = AsistenciaAmbiente.objects.filter(
                id_usuario__id_ficha=ficha_seleccionada_obj
            ).select_related('id_usuario', 'id_competencia')
            
            if aprendiz_busqueda:
                asistencias = asistencias.filter(
                    Q(id_usuario__nombre__icontains=aprendiz_busqueda) |
                    Q(id_usuario__apellido__icontains=aprendiz_busqueda) |
                    Q(id_usuario__cedula__icontains=aprendiz_busqueda)
                )
                try:
                    aprendiz_encontrado = Usuarios.objects.filter(
                        Q(id_ficha=ficha_seleccionada_obj) &
                        (Q(cedula=aprendiz_busqueda) |
                         Q(nombre__icontains=aprendiz_busqueda) |
                         Q(apellido__icontains=aprendiz_busqueda))
                    ).first()
                except:
                    pass
            
            if competencia_id:
                asistencias = asistencias.filter(id_competencia_id=competencia_id)
            if fecha_desde:
                asistencias = asistencias.filter(fecha__gte=fecha_desde)
            if fecha_hasta:
                asistencias = asistencias.filter(fecha__lte=fecha_hasta)
            if estado:
                asistencias = asistencias.filter(estado_asistencia=estado)
            
            if aprendiz_encontrado:
                asistencias_aprendiz = asistencias.filter(id_usuario=aprendiz_encontrado)
                total_asistio = asistencias_aprendiz.filter(estado_asistencia='asistio').count()
                total_inasistio = asistencias_aprendiz.filter(estado_asistencia='inasistio').count()
                total_retardo = asistencias_aprendiz.filter(estado_asistencia='retardo').count()
            
            asistencias = asistencias.order_by('-fecha', 'id_usuario__apellido')
            
        except Ficha.DoesNotExist:
            messages.error(request, 'La ficha seleccionada no existe')
    
    paginator = Paginator(asistencias, 20)
    page_number = request.GET.get('page', 1)
    page_obj = paginator.get_page(page_number)
    
    competencias = Competencia.objects.none()
    if ficha_seleccionada_obj:
        competencias = Competencia.objects.filter(
            id_programa=ficha_seleccionada_obj.id_programa
        )
    
    context = {
        'asistencias': page_obj,
        'fichas': fichas,
        'competencias': competencias,
        'ficha_seleccionada': int(ficha_id) if ficha_id else None,
        'ficha_seleccionada_obj': ficha_seleccionada_obj,
        'aprendiz_busqueda': aprendiz_busqueda,
        'aprendiz_encontrado': aprendiz_encontrado,
        'competencia_seleccionada': int(competencia_id) if competencia_id else None,
        'fecha_desde': fecha_desde,
        'fecha_hasta': fecha_hasta,
        'estado': estado,
        'total_asistio': total_asistio,
        'total_inasistio': total_inasistio,
        'total_retardo': total_retardo,
    }
    
    return render(request, 'consultar_asistenciaI.html', context)


# ==================== GESTIONAR JUSTIFICACIONES ====================

@login_required
def gestionar_justificaciones(request):
    """Vista para que el instructor gestione las justificaciones"""
    ficha_id = request.GET.get('ficha')
    jornada_id = request.GET.get('jornada')
    estado = request.GET.get('estado')
    fecha_desde = request.GET.get('fecha_desde')
    fecha_hasta = request.GET.get('fecha_hasta')
    aprendiz_busqueda = request.GET.get('aprendiz')
    
    fichas = Ficha.objects.all().select_related('id_programa')
    jornadas = Jornada.objects.all()
    
    justificaciones = Justificacion.objects.filter(
        id_asistencia_ambiente__isnull=False
    ).select_related('id_asistencia_ambiente').order_by('-fecha', '-id_justificacion')
    
    if ficha_id:
        justificaciones = justificaciones.filter(
            id_asistencia_ambiente__id_usuario__id_ficha_id=ficha_id
        )
    
    if jornada_id:
        justificaciones = justificaciones.filter(
            id_asistencia_ambiente__id_usuario__id_ficha__id_jornada_id=jornada_id
        )
    
    if estado:
        justificaciones = justificaciones.filter(estado=estado)
    
    if fecha_desde:
        justificaciones = justificaciones.filter(fecha__gte=fecha_desde)
    
    if fecha_hasta:
        justificaciones = justificaciones.filter(fecha__lte=fecha_hasta)
    
    if aprendiz_busqueda:
        justificaciones = justificaciones.filter(
            Q(id_asistencia_ambiente__id_usuario__nombre__icontains=aprendiz_busqueda) |
            Q(id_asistencia_ambiente__id_usuario__apellido__icontains=aprendiz_busqueda) |
            Q(id_asistencia_ambiente__id_usuario__cedula__icontains=aprendiz_busqueda)
        )
    
    paginator = Paginator(justificaciones, 15)
    page_number = request.GET.get('page', 1)
    page_obj = paginator.get_page(page_number)
    
    context = {
        'justificaciones': page_obj,
        'fichas': fichas,
        'jornadas': jornadas,
        'ficha_seleccionada': int(ficha_id) if ficha_id else None,
        'jornada_seleccionada': int(jornada_id) if jornada_id else None,
        'estado': estado,
        'fecha_desde': fecha_desde,
        'fecha_hasta': fecha_hasta,
        'aprendiz_busqueda': aprendiz_busqueda,
        'MEDIA_URL': settings.MEDIA_URL,
    }
    
    return render(request, 'gestionar_justificaciones.html', context)


# ==================== PROCESAR JUSTIFICACIÓN ====================

@login_required
def procesar_justificacion(request):
    """Vista para aprobar o rechazar una justificación"""
    if request.method == 'POST':
        justificacion_id = request.POST.get('justificacion_id')
        accion = request.POST.get('accion')
        observaciones = request.POST.get('observaciones', '')
        
        try:
            justificacion = Justificacion.objects.get(id_justificacion=justificacion_id)
            
            if accion == 'aprobar':
                justificacion.estado = 'Aprobado'
                if justificacion.id_asistencia_ambiente:
                    justificacion.id_asistencia_ambiente.estado_asistencia = 'Justificada'
                    justificacion.id_asistencia_ambiente.save()
                messages.success(request, 'Justificación aprobada correctamente')
                
            elif accion == 'rechazar':
                justificacion.estado = 'Rechazado'
                messages.success(request, 'Justificación rechazada')
            
            if observaciones:
                justificacion.observaciones = observaciones
            
            justificacion.save()
            
        except Justificacion.DoesNotExist:
            messages.error(request, 'Justificación no encontrada')
        
        return redirect('instructor:gestionar_justificaciones')
    
    return redirect('instructor:gestionar_justificaciones')


# ==================== CONSULTAR NOVEDADES ====================

@login_required
def consultar_novedades(request):
    """Vista para consultar novedades"""
    return render(request, 'gestion_asistencia_justificacion/instructor/consultar_novedades.html')


# ==================== GENERAR REPORTE ====================

@login_required
def generar_reporte(request):
    """Vista para generar reportes"""
    return render(request, 'generar_reporte.html')