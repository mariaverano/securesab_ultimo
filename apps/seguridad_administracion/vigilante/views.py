# apps/seguridad_administracion/vigilante/views.py

from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.db.models import Q, Count
from django.core.paginator import Paginator
from django.utils import timezone
from datetime import date, datetime, timedelta
import json

# Modelos de la misma app

# Modelos de otras apps
from apps.login.models import Usuarios
from apps.reporte_monitoreo.coordinador.models import AsistenciaSede
from apps.seguridad_administracion.vigilante.models import (Visitante, RegistroManual, Area)


@login_required
def iniciov(request):
    """
    Vista de inicio / dashboard del vigilante
    """
    hoy = date.today()
    
    # Visitantes que entraron hoy pero no han salido
    visitantes_dentro = Visitante.objects.filter(
        id_asistencia_sede__fecha=hoy,
        id_asistencia_sede__hora_salida__isnull=True
    ).count()
    
    # Estadísticas
    stats = {
        'totalVisitantes': Visitante.objects.count(),
        'visitantesDentro': visitantes_dentro,
        'movimientosHoy': RegistroManual.objects.filter(fecha=hoy).count(),
        'totalMovimientos': RegistroManual.objects.count(),
    }
    
    context = {
        'stats': stats,
        'vigilante_nombre': request.user.nombre or 'Vigilante',
        'vigilante_primer_nombre': request.user.nombre or 'Vigilante',
    }
    
    return render(request, 'iniciov.html', context)


@login_required
def consultar_invitado(request):
    """
    Vista para consultar invitados con filtros
    """
    # Obtener parámetros de la URL
    nombre = request.GET.get('nombre', '').strip()
    cedula = request.GET.get('cedula', '').strip()
    fecha_desde = request.GET.get('fechaDesde', '')
    fecha_hasta = request.GET.get('fechaHasta', '')
    page = request.GET.get('page', 1)
    area_id = request.GET.get('area', '')

    
    # Query base
    visitantes = Visitante.objects.select_related('id_asistencia_sede').all().order_by('-id_asistencia_sede__fecha', '-id_asistencia_sede__hora_entrada')
    
    # Aplicar filtros
    if nombre:
        visitantes = visitantes.filter(
            Q(nombre__icontains=nombre) | 
            Q(apellido__icontains=nombre)
        )
    
    if cedula:
        visitantes = visitantes.filter(cedula__icontains=cedula)
    
    if fecha_desde:
        visitantes = visitantes.filter(id_asistencia_sede__fecha__gte=fecha_desde)
    
    if fecha_hasta:
        visitantes = visitantes.filter(id_asistencia_sede__fecha__lte=fecha_hasta)

    if area_id:
        visitantes = visitantes.filter(id_area_id=area_id)


    # Paginación
    paginator = Paginator(visitantes, 15)
    page_obj = paginator.get_page(page)
    
    # Calcular números de página
    page_numbers = range(max(0, page_obj.number - 3), min(paginator.num_pages, page_obj.number + 2))
    
    # Fecha y hora actual
    ahora = datetime.now()
    
    areas = Area.objects.filter(activo=1).order_by('nombre')

    context = {
        'visitantes': page_obj,
        'fechaHoy': ahora.strftime('%d/%m/%Y'),
        'horaAhora': ahora.strftime('%H:%M:%S'),
        'areas': areas,
        'totalPages': paginator.num_pages,
        'currentPage': page_obj.number - 1,
        'pageNumbers': page_numbers,
        'success': request.GET.get('success', ''),
        'error': request.GET.get('error', ''),
    }
    
    return render(request, 'consultar_invitado.html', context)

@login_required
def entrada_invitado(request, visitante_id):
    visitante = get_object_or_404(Visitante, id_visitante=visitante_id)
    
    # Verificar si ya está dentro
    if visitante.id_asistencia_sede and not visitante.id_asistencia_sede.hora_salida:
        messages.warning(request, 'Este invitado ya está dentro de las instalaciones')
        return redirect('vigilante:consultar_invitado')
    
    # Crear nueva asistencia en sede
    nueva_asistencia = AsistenciaSede.objects.create(
        id_usuario=request.user,
        fecha=date.today(),
        hora_entrada=datetime.now().time(),
        estado_asistencia='Ingreso'
    )
    
    # Actualizar visitante
    visitante.id_asistencia_sede = nueva_asistencia
    visitante.save()
    
    messages.success(request, f'Entrada de {visitante.nombre} {visitante.apellido} registrada')
    return redirect('vigilante:consultar_invitado')  # 👈 Usa el namespace


@login_required
def salida_invitado(request, visitante_id):
    visitante = get_object_or_404(Visitante, id_visitante=visitante_id)
    
    if visitante.id_asistencia_sede and visitante.id_asistencia_sede.hora_salida:
        messages.warning(request, 'Este invitado ya tiene registrada la salida')
        return redirect('vigilante:consultar_invitado')
    
    asistencia = visitante.id_asistencia_sede
    asistencia.hora_salida = datetime.now().time()
    asistencia.estado_asistencia = 'Fuera'
    asistencia.save()
    
    messages.success(request, f'Salida de {visitante.nombre} {visitante.apellido} registrada')
    return redirect('vigilante:consultar_invitado') 


@login_required
def registrar_invitado(request):
    """
    Vista para registrar un nuevo invitado
    """
    # Obtener áreas para el select (para GET y para cuando hay error)
    areas = Area.objects.filter(activo=1).order_by('nombre')
    
    if request.method == 'POST':
        # Procesar el formulario
        nombre = request.POST.get('nombre', '').strip()
        apellido = request.POST.get('apellido', '').strip()
        cedula = request.POST.get('cedula', '').strip()
        motivo = request.POST.get('motivo', '').strip()
        area_id = request.POST.get('area', '')
        observaciones = request.POST.get('observaciones', '').strip()
        
        # Validaciones básicas
        if not nombre or not apellido or not cedula or not motivo:
            messages.error(request, 'Todos los campos obligatorios deben estar llenos')
            return render(request, 'registrar_invitado.html', {
                'areas': areas,
                'fechaHoy': date.today().strftime('%d/%m/%Y'),
                'horaAhora': datetime.now().strftime('%H:%M:%S'),
            })
        
        # Formatear nombres (primera letra mayúscula, resto minúscula)
        nombre = ' '.join([p.capitalize() for p in nombre.split()])
        apellido = ' '.join([p.capitalize() for p in apellido.split()])
        
        # Crear asistencia en sede
        asistencia = AsistenciaSede.objects.create(
            id_usuario=request.user,
            fecha=date.today(),
            hora_entrada=datetime.now().time(),
            estado_asistencia='Ingreso'
        )
        
        # Crear visitante con área
        visitante = Visitante.objects.create(
            nombre=nombre,
            apellido=apellido,
            cedula=cedula,
            motivo=motivo,
            id_area_id=area_id if area_id else None,  # 👈 Guardar área
            id_asistencia_sede=asistencia,
            observaciones=observaciones  # 👈 Guardar observaciones
        )
        
        messages.success(request, f'Invitado {nombre} {apellido} registrado exitosamente')
        return redirect('vigilante:consultar_invitado')
    
    fecha_actual = date.today()
    
    # GET - Mostrar formulario
    context = {
        'areas': areas,
        'fechaHoy': fecha_actual,
        'horaAhora': datetime.now().strftime('%H:%M:%S'),
    }
    return render(request, 'registrar_invitado.html', context)


@login_required
def salida_invitado(request, visitante_id):
    """
    Registrar la salida de un invitado
    """
    visitante = get_object_or_404(Visitante, id_visitante=visitante_id)
    
    if visitante.id_asistencia_sede and visitante.id_asistencia_sede.hora_salida:
        messages.warning(request, 'Este invitado ya tiene registrada la salida')
        return redirect('vigilante:consultar_invitado')
    
    asistencia = visitante.id_asistencia_sede
    asistencia.hora_salida = datetime.now().time()
    asistencia.estado_asistencia = 'Fuera'  # 👈 Actualizar estado
    asistencia.save()
    
    messages.success(request, f'Salida de {visitante.nombre} {visitante.apellido} registrada')
    return redirect('vigilante:consultar_invitado')

@login_required
def registro_manual(request):
    if request.method == 'POST':
        documento = request.POST.get('documento', '').strip()
        tipo_movimiento = request.POST.get('tipoMovimiento', '')
        motivo = request.POST.get('motivo', '').strip()
        
        # Si no se ingresó motivo, usar "Fallo Lectura Huella"
        if not motivo:
            motivo = 'Fallo Lectura Huella'
        
        if not documento:
            messages.error(request, 'El campo cédula/documento es obligatorio')
            return redirect('vigilante:registro_manual')
        
        if not tipo_movimiento:
            messages.error(request, 'Debe seleccionar un tipo de movimiento')
            return redirect('vigilante:registro_manual')
        
        # Buscar usuario
        try:
            usuario = Usuarios.objects.get(cedula=documento)
        except Usuarios.DoesNotExist:
            messages.error(request, f'El documento {documento} no está registrado en el sistema')
            return redirect('vigilante:registro_manual')
        
        if usuario.estado != 'Activo':
            messages.error(request, f'El usuario {usuario.nombre} {usuario.apellido} no está activo')
            return redirect('vigilante:registro_manual')
        
        asistencia = None
        
        # VALIDACIÓN: Para salida, verificar que hay un ingreso sin salida
        if tipo_movimiento == 'Salida':
            ultima_asistencia = AsistenciaSede.objects.filter(
                id_usuario=usuario,
                fecha=date.today(),
                hora_salida__isnull=True
            ).first()
            
            if not ultima_asistencia:
                messages.error(request, f'No se puede registrar salida. {usuario.nombre} {usuario.apellido} no tiene un ingreso registrado hoy')
                return redirect('vigilante:registro_manual')
        
        # Crear o actualizar asistencia_sede
        if tipo_movimiento == 'Ingreso':
            # Verificar que no tenga un ingreso sin salida
            ingreso_pendiente = AsistenciaSede.objects.filter(
                id_usuario=usuario,
                fecha=date.today(),
                hora_salida__isnull=True
            ).exists()
            
            if ingreso_pendiente:
                messages.warning(request, f'{usuario.nombre} {usuario.apellido} ya tiene un ingreso registrado sin salida')
                return redirect('vigilante:registro_manual')
            
            asistencia = AsistenciaSede.objects.create(
                id_usuario=usuario,
                fecha=date.today(),
                hora_entrada=datetime.now().time(),
                estado_asistencia='Ingreso'
            )
        elif tipo_movimiento == 'Salida':
            # Ya validamos que existe ingreso sin salida
            asistencia = ultima_asistencia
            asistencia.hora_salida = datetime.now().time()
            asistencia.estado_asistencia = 'Salida'
            asistencia.save()
        
        # Crear registro manual con la relación
        registro = RegistroManual.objects.create(
            id_usuario=usuario,
            id_asistencia_sede=asistencia,  # 👈 Relación directa
            documento=documento,
            tipo_movimiento=tipo_movimiento,
            fecha=date.today(),
            hora=datetime.now().time(),
            motivo=motivo,
            cedula=documento,
            fecha_registro=datetime.now(),
            nombres=f"{usuario.nombre} {usuario.apellido}",
            observaciones=motivo,
            tipo_registro='Manual'
        )
        
        messages.success(request, f'{tipo_movimiento} registrado exitosamente para {usuario.nombre} {usuario.apellido}')
        return redirect('vigilante:registro_manual')  # 👈 CORREGIDO: agregar 'vigilante:'
    
    # GET - Mostrar formulario
    registros_list = RegistroManual.objects.select_related('id_usuario', 'id_asistencia_sede').all().order_by('-fecha_registro')[:30]
    
    context = {
        'fechaHoy': date.today().strftime('%d/%m/%Y'),
        'horaAhora': datetime.now().strftime('%H:%M:%S'),
        'registrosList': registros_list,
    }
    
    return render(request, 'registro_manual.html', context)


@login_required
def historial(request):
    """
    Vista del historial de registros (visitantes + registros manuales)
    """
    # Obtener parámetros de filtro
    filtro_nombre = request.GET.get('nombre', '').strip()
    filtro_cedula = request.GET.get('cedula', '').strip()
    filtro_tipo = request.GET.get('tipo', '')
    filtro_fecha_desde = request.GET.get('fechaDesde', '')
    filtro_fecha_hasta = request.GET.get('fechaHasta', '')
    page = request.GET.get('page', 1)
    
    # ========== VISITANTES ==========
    visitantes = Visitante.objects.select_related('id_asistencia_sede').all().order_by('-id_asistencia_sede__fecha', '-id_asistencia_sede__hora_entrada')
    
    if filtro_nombre:
        visitantes = visitantes.filter(
            Q(nombre__icontains=filtro_nombre) | 
            Q(apellido__icontains=filtro_nombre)
        )
    
    if filtro_cedula:
        visitantes = visitantes.filter(cedula__icontains=filtro_cedula)
    
    if filtro_fecha_desde:
        visitantes = visitantes.filter(id_asistencia_sede__fecha__gte=filtro_fecha_desde)
    
    if filtro_fecha_hasta:
        visitantes = visitantes.filter(id_asistencia_sede__fecha__lte=filtro_fecha_hasta)
    
    # ========== REGISTROS MANUALES ==========
    registros_manual = RegistroManual.objects.select_related('id_usuario', 'id_asistencia_sede').all().order_by('-fecha_registro')
    
    if filtro_nombre:
        registros_manual = registros_manual.filter(
            Q(nombres__icontains=filtro_nombre) |
            Q(id_usuario__nombre__icontains=filtro_nombre) |
            Q(id_usuario__apellido__icontains=filtro_nombre)
        )
    
    if filtro_cedula:
        registros_manual = registros_manual.filter(
            Q(cedula__icontains=filtro_cedula) |
            Q(documento__icontains=filtro_cedula)
        )
    
    if filtro_fecha_desde:
        registros_manual = registros_manual.filter(fecha__gte=filtro_fecha_desde)
    
    if filtro_fecha_hasta:
        registros_manual = registros_manual.filter(fecha__lte=filtro_fecha_hasta)
    
    # ========== FILTRAR POR TIPO ==========
    if filtro_tipo == 'Visitante':
        registros_manual = RegistroManual.objects.none()
    elif filtro_tipo == 'Manual':
        visitantes = Visitante.objects.none()
    
    # ========== COMBINAR Y ORDENAR ==========
    # Convertir a listas
    lista_visitantes = list(visitantes)
    lista_registros = list(registros_manual)
    
    # Crear lista unificada con un campo 'fecha_orden' para ordenar
    registros_unificados = []
    
    for v in lista_visitantes:
        registros_unificados.append({
            'tipo': 'visitante',
            'objeto': v,
            'fecha_orden': v.id_asistencia_sede.fecha if v.id_asistencia_sede else date.min,
            'nombre': v.nombre,
            'apellido': v.apellido,
            'cedula': v.cedula,
            'motivo': v.motivo,
            'fecha': v.id_asistencia_sede.fecha if v.id_asistencia_sede else None,
            'hora_entrada': v.id_asistencia_sede.hora_entrada if v.id_asistencia_sede else None,
            'hora_salida': v.id_asistencia_sede.hora_salida if v.id_asistencia_sede else None,
            'estado': 'dentro' if (v.id_asistencia_sede and not v.id_asistencia_sede.hora_salida) else 'fuera',
            'registrado_por': v.id_asistencia_sede.id_instructor if v.id_asistencia_sede else None,
        })
    
    for r in lista_registros:
        registros_unificados.append({
            'tipo': 'manual',
            'objeto': r,
            'fecha_orden': r.fecha,
            'nombre': r.nombres or (r.id_usuario.nombre if r.id_usuario else ''),
            'apellido': r.id_usuario.apellido if r.id_usuario else '',
            'cedula': r.cedula or r.documento,
            'motivo': r.motivo,
            'fecha': r.fecha,
            'hora': r.hora,
            'tipo_movimiento': r.tipo_movimiento,
            'usuario_nombre': f"{r.id_usuario.nombre} {r.id_usuario.apellido}" if r.id_usuario else '',
            'estado': r.tipo_movimiento,
        })
    
    # Ordenar por fecha descendente
    registros_unificados.sort(key=lambda x: x['fecha_orden'] or date.min, reverse=True)
    
    # Paginación
    paginator = Paginator(registros_unificados, 20)
    page_obj = paginator.get_page(page)
    
    # Calcular números de página
    page_numbers = range(max(0, page_obj.number - 3), min(paginator.num_pages, page_obj.number + 2))
    
    # Fecha y hora actual
    ahora = datetime.now()
    
    context = {
        'visitantes': visitantes if filtro_tipo != 'Manual' else None,
        'registrosManual': registros_manual if filtro_tipo != 'Visitante' else None,
        'registros_unificados': page_obj,
        'fechaHoy': ahora.strftime('%d/%m/%Y'),
        'horaAhora': ahora.strftime('%H:%M:%S'),
        'filtroNombre': filtro_nombre,
        'filtroCedula': filtro_cedula,
        'filtroTipo': filtro_tipo,
        'filtroFechaDesde': filtro_fecha_desde,
        'filtroFechaHasta': filtro_fecha_hasta,
        'totalPages': paginator.num_pages,
        'currentPage': page_obj.number - 1,
        'pageNumbers': page_numbers,
    }
    
    return render(request, 'historial.html', context)