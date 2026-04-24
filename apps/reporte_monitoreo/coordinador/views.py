from django.shortcuts import render, redirect
from django.contrib.auth.decorators import login_required
from django.db.models import Q, Count
from django.utils import timezone
from datetime import timedelta
from django.core.paginator import Paginator
from django.views.decorators.http import require_http_methods 
from django.contrib import messages 
from django.http import HttpResponse
from django.conf import settings
from django.template.loader import render_to_string
from io import BytesIO
import csv
import json
import os
from reportlab.lib.pagesizes import letter, landscape
from reportlab.lib import colors
from reportlab.pdfgen import canvas
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
import base64


# Importar modelos desde reporte_monitoreo.models
from apps.login.models import Usuarios, RoleUser, Roles
from apps.reporte_monitoreo.coordinador.models import (
    Ficha, AsistenciaAmbiente, AsistenciaSede, 
    Justificacion, Novedad, Jornada
)

@login_required
def inicio(request):
    """
    Vista principal del dashboard del coordinador
    """
    hoy = timezone.localdate()
    
    # ==================== DATOS DEL COORDINADOR ====================
    # Obtener el coordinador actual (el usuario logueado)
    coordinador = request.user
    
    # Datos básicos del coordinador
    coordinador_nombre = f"{coordinador.nombre or ''} {coordinador.apellido or ''}".strip() or 'Coordinador'
    coordinador_primer_nombre = coordinador.nombre or coordinador_nombre
    
    # ==================== ESTADÍSTICAS PRINCIPALES ====================
    
    # Total de fichas activas
    total_fichas_activas = Ficha.objects.filter(
        Q(estado__icontains='activa') | Q(estado__icontains='activo')
    ).count()
    
    # Si no hay fichas marcadas como activas, mostrar todas
    if total_fichas_activas == 0:
        total_fichas_activas = Ficha.objects.count()
    
    # Total de aprendices (usuarios con ficha asignada)
    total_aprendices = Usuarios.objects.filter(
        id_ficha__isnull=False
    ).exclude(
        Q(nombre__icontains='instructor') | 
        Q(nombre__icontains='coordinador') |
        Q(apellido__icontains='instructor') |
        Q(apellido__icontains='coordinador')
    ).count()
    
    # Presentes en sede hoy
    presentes_sede_hoy = AsistenciaSede.objects.filter(
        fecha=hoy,
        estado_asistencia__icontains='presente'
    ).count()
    
    # Total asistencias en sede hoy
    total_asistencia_sede_hoy = AsistenciaSede.objects.filter(fecha=hoy).count()
    
    # Porcentaje de asistencia hoy
    porcentaje_asistencia_hoy = 0
    if total_asistencia_sede_hoy > 0:
        porcentaje_asistencia_hoy = round((presentes_sede_hoy / total_asistencia_sede_hoy) * 100, 1)
    
    # Justificaciones pendientes
    justificaciones_pendientes = Justificacion.objects.filter(
        Q(estado__icontains='pendiente')
    ).count()
    
    # ==================== DATOS PARA GRÁFICOS ====================
    
    # Datos de asistencias semanales
    inicio_semana = hoy - timedelta(days=hoy.weekday())
    labels_semana = ['Lun', 'Mar', 'Mie', 'Jue', 'Vie']
    
    presentes_semana = []
    ausentes_semana = []
    
    for offset in range(5):  # Solo días laborables (lun-vie)
        fecha = inicio_semana + timedelta(days=offset)
        
        # Presentes en ambiente (asistieron)
        presentes = AsistenciaAmbiente.objects.filter(
            fecha=fecha,
            estado_asistencia__icontains='asistio'
        ).count()
        presentes_semana.append(presentes)
        
        # Ausentes en ambiente (inasistieron)
        ausentes = AsistenciaAmbiente.objects.filter(
            fecha=fecha,
            estado_asistencia__icontains='inasistio'
        ).count()
        ausentes_semana.append(ausentes)
    
    # Datos de novedades
    novedades_pendientes = Novedad.objects.filter(
        Q(estado__icontains='pendiente')
    ).count()
    
    novedades_en_proceso = Novedad.objects.filter(
        Q(estado__icontains='proceso') | Q(estado__icontains='curso')
    ).count()
    
    novedades_resueltas = Novedad.objects.filter(
        Q(estado__icontains='resuelto') | Q(estado__icontains='cerrado')
    ).count()
    
    # ==================== DATOS PARA ACTIVIDAD RECIENTE ====================
    # (Ejemplo - puedes personalizar según lo que quieras mostrar)
    actividad_reciente = [
        {
            'icono': 'success',
            'texto': 'Justificación aprobada - María García',
            'tiempo': 'Hace 15 minutos'
        },
        {
            'icono': 'warning',
            'texto': 'Nueva novedad urgente registrada',
            'tiempo': 'Hace 1 hora'
        },
        {
            'icono': 'info',
            'texto': '3 nuevos aprendices registrados',
            'tiempo': 'Hace 2 horas'
        },
        {
            'icono': 'danger',
            'texto': '5 ausencias reportadas - Ficha 2654123',
            'tiempo': 'Hace 3 horas'
        },
    ]
    
    # ==================== PREPARAR DATOS PARA GRÁFICOS (JSON) ====================
    dashboard_data = {
        'labels_semana': labels_semana,
        'presentes_semana': presentes_semana,
        'ausentes_semana': ausentes_semana,
        'novedades': [novedades_pendientes, novedades_en_proceso, novedades_resueltas],
    }
    
    # ==================== CONTEXTO PARA EL TEMPLATE ====================
    context = {
        # Datos del coordinador
        'coordinador_nombre': coordinador_nombre,
        'coordinador_primer_nombre': coordinador_primer_nombre,
        'coordinador_correo': coordinador.correo or '',
        
        # KPIs
        'total_fichas_activas': total_fichas_activas,
        'total_aprendices': total_aprendices,
        'presentes_sede_hoy': presentes_sede_hoy,
        'justificaciones_pendientes': justificaciones_pendientes,
        'porcentaje_asistencia_hoy': porcentaje_asistencia_hoy,
        
        # Datos para gráficos
        'fecha_dashboard': hoy,
        'dashboard_data_json': json.dumps(dashboard_data),
        
        # Actividad reciente (opcional)
        'actividad_reciente': actividad_reciente,
    }
    
    return render(request, 'inicio.html', context)


@login_required
def _construir_queryset_asistencia_ambiente(request):
    """
    Construye el queryset de asistencia ambiente aplicando los mismos filtros GET.
    Se reutiliza en listado y exportaciones para mantener consistencia.
    """
    ficha_id = request.GET.get('ficha')
    documento = request.GET.get('documento')
    fecha = request.GET.get('fecha')
    estado = request.GET.get('estado')
    jornada_id = request.GET.get('jornada')
    instructor_id = request.GET.get('instructor')

    asistencias = AsistenciaAmbiente.objects.select_related(
        'id_usuario__id_ficha__id_jornada',
        'id_competencia',
        'id_instructor'
    ).all()

    if ficha_id and ficha_id != 'all':
        asistencias = asistencias.filter(id_usuario__id_ficha_id=ficha_id)

    if documento:
        asistencias = asistencias.filter(
            Q(id_usuario__cedula__icontains=documento) |
            Q(id_usuario__nombre__icontains=documento) |
            Q(id_usuario__apellido__icontains=documento)
        )

    if fecha:
        asistencias = asistencias.filter(fecha=fecha)

    if estado and estado != 'all':
        if estado.lower() in ['justificado', 'justificada']:
            asistencias = asistencias.filter(
                Q(estado_asistencia__iexact='justificado') |
                Q(estado_asistencia__iexact='justificada')
            )
        else:
            asistencias = asistencias.filter(estado_asistencia__iexact=estado)

    if jornada_id and jornada_id != 'all':
        asistencias = asistencias.filter(id_usuario__id_ficha__id_jornada_id=jornada_id)

    if instructor_id and instructor_id != 'all':
        asistencias = asistencias.filter(id_instructor_id=instructor_id)

    return asistencias.order_by('-fecha')


@login_required
def asistencia_ambiente(request):
    """
    Vista para mostrar asistencias en ambiente con filtros
    """
    ficha_id = request.GET.get('ficha')
    documento = request.GET.get('documento')
    fecha = request.GET.get('fecha')
    estado = request.GET.get('estado')
    jornada_id = request.GET.get('jornada')
    instructor_id = request.GET.get('instructor')

    asistencias = _construir_queryset_asistencia_ambiente(request)
    
    # Ordenar por fecha descendente
    asistencias = asistencias.order_by('-fecha')
    
    # Paginación
    paginator = Paginator(asistencias, 50)
    page_number = request.GET.get('page', 1)
    page_obj = paginator.get_page(page_number)
    
    # Obtener fichas para el filtro
    fichas = Ficha.objects.filter(
        estado__icontains='activa'
    ).order_by('numero_ficha')
    
    # 👇 NUEVO - Obtener jornadas
    jornadas = Jornada.objects.all().order_by('nombre_jornada')

    # Instructores para filtro (prioriza usuarios con rol Instructor).
    instructores = Usuarios.objects.filter(
        roleuser__role__name__icontains='instructor'
    ).order_by('nombre', 'apellido').distinct()

    if not instructores.exists():
        instructores = Usuarios.objects.filter(
            asistencias_instructor__isnull=False
        ).order_by('nombre', 'apellido').distinct()
    
    context = {
        'asistencias': page_obj,
        'fichas': fichas,
        'jornadas': jornadas,  # 👏 AHORA SÍ
        'instructores': instructores,
        'filtros': {
            'ficha': ficha_id or '',
            'documento': documento or '',
            'fecha': fecha or '',
            'estado': estado or '',
            'jornada': jornada_id or '',
            'instructor': instructor_id or '',
        }
    }
    
    return render(request, 'asistencia_ambiente.html', context)


@login_required
def exportar_asistencia_ambiente_csv(request):
    """
    Exporta asistencia ambiente en CSV aplicando los mismos filtros del listado.
    """
    asistencias = _construir_queryset_asistencia_ambiente(request)

    response = HttpResponse(content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = 'attachment; filename="reporte_asistencia_ambiente.csv"'
    response.write('\ufeff')

    writer = csv.writer(response)
    writer.writerow([
        'Documento', 'Nombre', 'Apellido', 'Ficha', 'Jornada',
        'Fecha', 'Estado', 'Competencia', 'Instructor'
    ])

    for asistencia in asistencias:
        usuario = asistencia.id_usuario
        ficha = usuario.id_ficha
        jornada = ficha.id_jornada if ficha else None
        competencia = asistencia.id_competencia
        instructor = asistencia.id_instructor

        writer.writerow([
            usuario.cedula if usuario else '',
            usuario.nombre if usuario else '',
            usuario.apellido if usuario else '',
            ficha.numero_ficha if ficha else '',
            jornada.nombre_jornada if jornada else '',
            asistencia.fecha.strftime('%Y-%m-%d') if asistencia.fecha else '',
            asistencia.estado_asistencia or '',
            competencia.nombre_competencia if competencia and hasattr(competencia, 'nombre_competencia') else str(competencia or ''),
            f"{getattr(instructor, 'nombre', '')} {getattr(instructor, 'apellido', '')}".strip(),
        ])

    return response


@login_required
def exportar_asistencia_ambiente_pdf(request):
    """
    Exporta asistencia ambiente en PDF aplicando los mismos filtros del listado.
    """
    asistencias = _construir_queryset_asistencia_ambiente(request)
    
    # Limitar para el PDF para no desbordar memoria con xhtml2pdf
    asistencias = asistencias[:800]

    total = asistencias.count()
    estados = {'asistio': 0, 'inasistio': 0, 'justificada': 0}
    resumen_fichas = {}
    
    registros = []
    
    for asistencia in asistencias:
        usuario = asistencia.id_usuario
        ficha = getattr(usuario, 'id_ficha', None)
        jornada = getattr(ficha, 'id_jornada', None)
        instructor = getattr(asistencia, 'id_instructor', None)
        
        nombre_completo = f"{getattr(usuario, 'nombre', '')} {getattr(usuario, 'apellido', '')}".strip()
        
        # Iniciales para el avatar
        iniciales = ''
        if getattr(usuario, 'nombre', ''):
            iniciales += usuario.nombre[0].upper()
        if getattr(usuario, 'apellido', ''):
            iniciales += usuario.apellido[0].upper()
        if not iniciales:
            iniciales = 'NA'
            
        estado = (asistencia.estado_asistencia or '').lower()
        if 'asisti' in estado and not 'inasisti' in estado:
            estado_key = 'asistio'
        elif 'inasisti' in estado:
            estado_key = 'inasistio'
        elif 'justificad' in estado:
            estado_key = 'justificada'
        else:
            estado_key = estado
            
        if estado_key in estados:
            estados[estado_key] += 1
        elif estado_key:
            estados[estado_key] = 1

        ficha_numero = getattr(ficha, 'numero_ficha', 'Sin ficha')
        if ficha_numero not in resumen_fichas:
            resumen_fichas[ficha_numero] = {
                'ficha': ficha_numero,
                'total': 0,
                'inasistio': 0,
                'justificada': 0,
                'sin_instructor': 0,
            }

        resumen_fichas[ficha_numero]['total'] += 1
        if estado_key == 'inasistio':
            resumen_fichas[ficha_numero]['inasistio'] += 1
        if estado_key == 'justificada':
            resumen_fichas[ficha_numero]['justificada'] += 1
        if not instructor:
            resumen_fichas[ficha_numero]['sin_instructor'] += 1

        nombre_instructor = f"{getattr(instructor, 'nombre', '')} {getattr(instructor, 'apellido', '')}".strip()
            
        registros.append({
            'documento': getattr(usuario, 'cedula', '-'),
            'nombre': nombre_completo or '-',
            'iniciales': iniciales[:2],
            'ficha': getattr(ficha, 'numero_ficha', 'Sin ficha'),
            'jornada': getattr(jornada, 'nombre_jornada', 'No asignada'),
            'instructor': nombre_instructor or 'No asignado',
            'fecha': asistencia.fecha.strftime('%Y-%m-%d') if asistencia.fecha else '-',
            'estado': estado,
        })
        
    asistio = estados.get('asistio', 0)
    inasistio = estados.get('inasistio', 0)
    justificada = estados.get('justificada', 0)

    alertas_ficha = []
    for item in resumen_fichas.values():
        total_ficha = item['total'] or 1
        pct_inas = round((item['inasistio'] / total_ficha) * 100, 1)
        nivel = 'Baja'
        if item['inasistio'] >= 3 or pct_inas >= 30:
            nivel = 'Alta'
        elif item['inasistio'] >= 1 or pct_inas >= 15:
            nivel = 'Media'

        alertas_ficha.append({
            'ficha': item['ficha'],
            'total': item['total'],
            'inasistio': item['inasistio'],
            'justificada': item['justificada'],
            'sin_instructor': item['sin_instructor'],
            'pct_inasistencia': pct_inas,
            'nivel': nivel,
        })

    alertas_ficha = sorted(
        alertas_ficha,
        key=lambda a: (a['nivel'] == 'Alta', a['inasistio'], a['sin_instructor']),
        reverse=True
    )[:8]
    
    # Manejar locale para español (meses en español)
    try:
        import locale
        locale.setlocale(locale.LC_TIME, 'es_ES.UTF-8')
    except:
        pass

    fecha_filtro = request.GET.get('fecha') or ''
    if fecha_filtro:
        try:
            from datetime import datetime
            fecha_filtro = datetime.strptime(fecha_filtro, '%Y-%m-%d').strftime('%d de %B de %Y')
        except Exception:
            pass

    instructor_filtro = request.GET.get('instructor') or ''
    instructor_filtro_display = 'Todos'
    if instructor_filtro and instructor_filtro != 'all':
        instructor_obj = Usuarios.objects.filter(id_usuario=instructor_filtro).first()
        if instructor_obj:
            instructor_filtro_display = f"{instructor_obj.nombre or ''} {instructor_obj.apellido or ''}".strip() or 'Todos'
        
    context = {
        'total': total,
        'fecha_actual': timezone.localtime(timezone.now()).strftime('%d de %B de %Y'),
        'filtros_display': {
            'ficha': request.GET.get('ficha') or 'Todas las Fichas',
            'documento': request.GET.get('documento') or 'Todos',
            'fecha': fecha_filtro or 'Todas',
            'estado': request.GET.get('estado') or 'Todos',
            'jornada': request.GET.get('jornada') or 'Todas las Jornadas',
            'instructor': instructor_filtro_display,
        },
        'asistio': asistio,
        'inasistio': inasistio,
        'justificada': justificada,
        'pct_asistio': round((asistio / total) * 100, 2) if total else 0,
        'pct_inasistio': round((inasistio / total) * 100, 2) if total else 0,
        'pct_justificada': round((justificada / total) * 100, 2) if total else 0,
        'registros': registros,
        'alertas_ficha': alertas_ficha,
    }
    
    # Buscar logo
    logo_path = None
    try:
        candidate_folders = [
            os.path.join(settings.BASE_DIR, 'apps', 'reporte_monitoreo', 'static', 'imagen logo sena'),
            os.path.join(settings.BASE_DIR, 'apps', 'reporte_monitoreo', 'coordinador', 'static', 'imagen logo sena'),
            os.path.join(settings.BASE_DIR, 'apps', 'reporte_monitoreo', 'coordinador', 'static', 'img'),
            os.path.join(settings.BASE_DIR, 'apps', 'static', 'img'),
            os.path.join(settings.BASE_DIR, 'static', 'img'),
        ]
        for imagen_folder in candidate_folders:
            if os.path.isdir(imagen_folder):
                preferred = os.path.join(imagen_folder, 'logoSenaNaranja.png')
                if os.path.exists(preferred):
                    logo_path = preferred
                    break
                for fname in os.listdir(imagen_folder):
                    if fname.lower().endswith(('.png', '.jpg', '.jpeg')):
                        logo_path = os.path.join(imagen_folder, fname)
                        break
            if logo_path:
                break
    except Exception:
        logo_path = None

    if logo_path:
        logo_path = 'file://' + logo_path.replace('\\', '/')
        try:
            file_path_real = logo_path.replace('file://', '')
            with open(file_path_real, 'rb') as f:
                data = f.read()
            mime = 'image/png'
            if file_path_real.lower().endswith('.jpg') or file_path_real.lower().endswith('.jpeg'):
                mime = 'image/jpeg'
            logo_data = 'data:' + mime + ';base64,' + base64.b64encode(data).decode('utf-8')
        except Exception:
            logo_data = None
    else:
        logo_data = None

    context['logo_path'] = logo_path
    context['logo_data'] = logo_data

    try:
        from xhtml2pdf import pisa
    except ImportError:
        return HttpResponse('La librería xhtml2pdf no está disponible en el entorno.', status=500)

    html_string = render_to_string('reporte_ambiente.html', context, request=request)
    response = HttpResponse(content_type='application/pdf')
    response['Content-Disposition'] = 'attachment; filename="reporte_asistencia_ambiente.pdf"'

    # Primero intentamos con xhtml2pdf para respetar el template HTML.
    # Si falla por limitaciones de layout, generamos un PDF estable con ReportLab.
    try:
        pdf_buffer = BytesIO()
        pdf_status = pisa.CreatePDF(html_string, dest=pdf_buffer, encoding='utf-8')
        if not pdf_status.err:
            response.write(pdf_buffer.getvalue())
            return response
    except Exception:
        pass

    # Fallback robusto con ReportLab
    buffer_fallback = BytesIO()
    pdf = canvas.Canvas(buffer_fallback, pagesize=landscape(letter))
    width, height = landscape(letter)

    if logo_path:
        try:
            logo_file = logo_path.replace('file://', '')
            logo_img = ImageReader(logo_file)
            pdf.drawImage(logo_img, width - 120, height - 58, width=88, height=30, preserveAspectRatio=True, mask='auto')
        except Exception:
            pass

    y = height - 36
    pdf.setFont('Helvetica-Bold', 12)
    pdf.drawString(30, y, 'REPORTE DE ASISTENCIA EN AMBIENTE')
    y -= 14

    pdf.setFont('Helvetica', 8)
    pdf.drawString(30, y, f'Fecha de generacion: {context.get("fecha_actual", "-")}')
    y -= 12
    pdf.drawString(30, y, f'Ficha: {context["filtros_display"].get("ficha", "Todas")}' )
    y -= 10
    pdf.drawString(30, y, f'Documento/Nombre: {context["filtros_display"].get("documento", "Todos")}' )
    y -= 10
    pdf.drawString(30, y, f'Fecha: {context["filtros_display"].get("fecha", "Todas")}' )
    y -= 10
    pdf.drawString(30, y, f'Estado: {context["filtros_display"].get("estado", "Todos")}' )
    y -= 10
    pdf.drawString(30, y, f'Jornada: {context["filtros_display"].get("jornada", "Todas")}' )
    y -= 10
    pdf.drawString(30, y, f'Instructor: {context["filtros_display"].get("instructor", "Todos")}' )
    y -= 16


    pdf.setFont('Helvetica-Bold', 8)
    pdf.drawString(30, y, f'Total: {total}')
    pdf.drawString(130, y, f'Asistio: {asistio} ({context.get("pct_asistio", 0)}%)')
    pdf.drawString(285, y, f'Inasistio: {inasistio} ({context.get("pct_inasistio", 0)}%)')
    pdf.drawString(460, y, f'Justificada: {justificada} ({context.get("pct_justificada", 0)}%)')
    y -= 16

    headers = ['Documento', 'Nombre', 'Instructor', 'Ficha', 'Jornada', 'Fecha', 'Estado']
    x_positions = [20, 95, 250, 420, 475, 545, 615]
    col_widths = [72, 150, 160, 50, 65, 65, 70]

    pdf.setFont('Helvetica-Bold', 8)
    for i, h in enumerate(headers):
        pdf.drawString(x_positions[i], y, h)
    y -= 8
    pdf.line(30, y, 680, y)
    y -= 10

    pdf.setFont('Helvetica', 7)
    for r in registros:
        if y < 38:
            pdf.showPage()
            y = height - 36
            pdf.setFont('Helvetica-Bold', 8)
            for i, h in enumerate(headers):
                pdf.drawString(x_positions[i], y, h)
            y -= 8
            pdf.line(30, y, 680, y)
            y -= 10
            pdf.setFont('Helvetica', 7)

        estado_texto = (r.get('estado') or '').title() or '-'
        row_values = [
            str(r.get('documento', '-')),
            str(r.get('nombre', '-')),
            str(r.get('instructor', '-')),
            str(r.get('ficha', '-')),
            str(r.get('jornada', '-')),
            str(r.get('fecha', '-')),
            estado_texto,
        ]

        for i, value in enumerate(row_values):
            max_chars = max(6, int(col_widths[i] / 4.2))
            safe_value = value if len(value) <= max_chars else value[:max_chars - 3] + '...'
            pdf.drawString(x_positions[i], y, safe_value)

        y -= 10

    y -= 8
    if y < 70:
        pdf.showPage()
        y = height - 36

    pdf.setFont('Helvetica-Bold', 8)
    pdf.drawString(30, y, 'ALERTAS POR FICHA (COORDINACION)')
    y -= 10
    pdf.setFont('Helvetica', 7)
    for alerta in alertas_ficha:
        if y < 30:
            pdf.showPage()
            y = height - 36
            pdf.setFont('Helvetica-Bold', 8)
            pdf.drawString(30, y, 'ALERTAS POR FICHA (COORDINACION)')
            y -= 10
            pdf.setFont('Helvetica', 7)

        linea = (
            f"Ficha {alerta['ficha']} | Nivel: {alerta['nivel']} | "
            f"Inasistencias: {alerta['inasistio']} ({alerta['pct_inasistencia']}%) | "
            f"Justificadas: {alerta['justificada']} | Sin instructor: {alerta['sin_instructor']}"
        )
        pdf.drawString(30, y, linea)
        y -= 9

    pdf.save()
    response.write(buffer_fallback.getvalue())
    return response


@login_required
def asistencia_sede(request):
    """
    Vista para mostrar la asistencia en sede directamente en el navegador.
    """
    # Obtener filtros de la URL
    ficha_id = request.GET.get('ficha')
    documento = request.GET.get('documento')
    fecha = request.GET.get('fecha')
    hora_entrada = request.GET.get('hora_entrada')
    hora_salida = request.GET.get('hora_salida')
    jornada_id = request.GET.get('jornada')  # NUEVO: filtro de jornada
    rol_filtro = request.GET.get('rol')
    
    # Query base - AÑADIMOS id_jornada en el select_related
    asistencias = AsistenciaSede.objects.select_related(
        'id_usuario__id_ficha__id_jornada'  # Modificado para incluir jornada
    ).all()
    
    # Aplicar filtros
    if ficha_id and ficha_id != 'all':
        asistencias = asistencias.filter(
            id_usuario__id_ficha_id=ficha_id
        )
    
    if documento:
        asistencias = asistencias.filter(
            Q(id_usuario__cedula__icontains=documento) |
            Q(id_usuario__nombre__icontains=documento) |
            Q(id_usuario__apellido__icontains=documento)
        )
    
    if fecha:
        asistencias = asistencias.filter(fecha=fecha)
    
    if hora_entrada:
        try:
            h, m = hora_entrada.split(':')[:2]
            asistencias = asistencias.filter(hora_entrada__hour=h, hora_entrada__minute=m)
        except (ValueError, TypeError):
            asistencias = asistencias.filter(hora_entrada=hora_entrada)
    
    if hora_salida:
        try:
            h, m = hora_salida.split(':')[:2]
            asistencias = asistencias.filter(hora_salida__hour=h, hora_salida__minute=m)
        except (ValueError, TypeError):
            asistencias = asistencias.filter(hora_salida=hora_salida)
    
    # NUEVO: Filtro por jornada
    if jornada_id and jornada_id != 'all':
        asistencias = asistencias.filter(
            id_usuario__id_ficha__id_jornada_id=jornada_id
        )
    
    if rol_filtro and rol_filtro != 'all':
        # Filtrar usuarios que tengan el rol específico en role_user
        usuarios_con_rol = RoleUser.objects.filter(
            role__name__iexact=rol_filtro
        ).values_list('id_usuario', flat=True)
        asistencias = asistencias.filter(id_usuario__id_usuario__in=usuarios_con_rol)
    
    
    # Ordenar por fecha descendente
    asistencias = asistencias.order_by('-fecha', '-hora_entrada')
    
    # Paginación
    paginator = Paginator(asistencias, 50)
    page_number = request.GET.get('page', 1)
    page_obj = paginator.get_page(page_number)
    
    # Obtener fichas para el filtro
    fichas = Ficha.objects.filter(
        estado__icontains='activa'
    ).order_by('numero_ficha')
    
    # NUEVO: Obtener todas las jornadas para el filtro
    jornadas = Jornada.objects.all().order_by('nombre_jornada')

    roles = Roles.objects.all().order_by('name')

    
    context = {
        'asistencias': page_obj,
        'fichas': fichas,
        'jornadas': jornadas,
        'roles': roles,
        'filtros': {
            'ficha': ficha_id or '',
            'documento': documento or '',
            'fecha': fecha or '',
            'hora_entrada': hora_entrada or '',
            'hora_salida': hora_salida or '',
            'jornada': jornada_id or '',
            'rol': rol_filtro or '',
        }
    }
    
    return render(request, 'asistencia_sede.html', context)


@login_required
def exportar_asistencia_sede(request):
    """Exporta asistencias en sede a CSV aplicando los mismos filtros."""
    ficha_id = request.GET.get('ficha')
    documento = request.GET.get('documento')
    fecha = request.GET.get('fecha')
    hora_entrada = request.GET.get('hora_entrada')
    hora_salida = request.GET.get('hora_salida')
    jornada_id = request.GET.get('jornada')
    rol_filtro = request.GET.get('rol')

    asistencias = AsistenciaSede.objects.select_related(
        'id_usuario__id_ficha__id_jornada'
    ).all()

    if ficha_id and ficha_id != 'all':
        asistencias = asistencias.filter(id_usuario__id_ficha_id=ficha_id)

    if documento:
        asistencias = asistencias.filter(
            Q(id_usuario__cedula__icontains=documento) |
            Q(id_usuario__nombre__icontains=documento) |
            Q(id_usuario__apellido__icontains=documento)
        )

    if fecha:
        asistencias = asistencias.filter(fecha=fecha)

    if hora_entrada:
        try:
            h, m = hora_entrada.split(':')[:2]
            asistencias = asistencias.filter(hora_entrada__hour=h, hora_entrada__minute=m)
        except (ValueError, TypeError):
            asistencias = asistencias.filter(hora_entrada=hora_entrada)

    if hora_salida:
        try:
            h, m = hora_salida.split(':')[:2]
            asistencias = asistencias.filter(hora_salida__hour=h, hora_salida__minute=m)
        except (ValueError, TypeError):
            asistencias = asistencias.filter(hora_salida=hora_salida)

    if jornada_id and jornada_id != 'all':
        asistencias = asistencias.filter(id_usuario__id_ficha__id_jornada_id=jornada_id)

    if rol_filtro and rol_filtro != 'all':
        usuarios_con_rol = RoleUser.objects.filter(
            role__name__iexact=rol_filtro
        ).values_list('id_usuario', flat=True)
        asistencias = asistencias.filter(id_usuario__id_usuario__in=usuarios_con_rol)

    asistencias = asistencias.order_by('-fecha', '-hora_entrada')

    response = HttpResponse(content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = 'attachment; filename="reporte_asistencia_sede.csv"'
    response.write('\ufeff')

    writer = csv.writer(response)
    writer.writerow([
        'Documento', 'Nombre', 'Apellido', 'Ficha', 'Jornada',
        'Fecha', 'Hora entrada', 'Hora salida'
    ])

    for asistencia in asistencias:
        usuario = asistencia.id_usuario
        ficha = getattr(usuario, 'id_ficha', None)
        jornada = getattr(ficha, 'id_jornada', None)

        writer.writerow([
            getattr(usuario, 'cedula', ''),
            getattr(usuario, 'nombre', ''),
            getattr(usuario, 'apellido', ''),
            getattr(ficha, 'numero_ficha', ''),
            getattr(jornada, 'nombre_jornada', ''),
            asistencia.fecha.strftime('%Y-%m-%d') if asistencia.fecha else '',
            asistencia.hora_entrada.strftime('%H:%M') if asistencia.hora_entrada else '',
            asistencia.hora_salida.strftime('%H:%M') if asistencia.hora_salida else '',
        ])

    return response


@login_required
def exportar_asistencia_sede_pdf(request):
    """Exporta asistencias en sede a PDF usando una plantilla HTML ordenada."""
    ficha_id = request.GET.get('ficha')
    documento = request.GET.get('documento')
    fecha = request.GET.get('fecha')
    hora_entrada = request.GET.get('hora_entrada')
    hora_salida = request.GET.get('hora_salida')
    jornada_id = request.GET.get('jornada')
    rol_filtro = request.GET.get('rol')

    asistencias = AsistenciaSede.objects.select_related(
        'id_usuario__id_ficha__id_jornada'
    ).all()

    if ficha_id and ficha_id != 'all':
        asistencias = asistencias.filter(id_usuario__id_ficha_id=ficha_id)

    if documento:
        asistencias = asistencias.filter(
            Q(id_usuario__cedula__icontains=documento) |
            Q(id_usuario__nombre__icontains=documento) |
            Q(id_usuario__apellido__icontains=documento)
        )

    if fecha:
        asistencias = asistencias.filter(fecha=fecha)

    if hora_entrada:
        try:
            h, m = hora_entrada.split(':')[:2]
            asistencias = asistencias.filter(hora_entrada__hour=h, hora_entrada__minute=m)
        except (ValueError, TypeError):
            asistencias = asistencias.filter(hora_entrada=hora_entrada)

    if hora_salida:
        try:
            h, m = hora_salida.split(':')[:2]
            asistencias = asistencias.filter(hora_salida__hour=h, hora_salida__minute=m)
        except (ValueError, TypeError):
            asistencias = asistencias.filter(hora_salida=hora_salida)

    if jornada_id and jornada_id != 'all':
        asistencias = asistencias.filter(id_usuario__id_ficha__id_jornada_id=jornada_id)

    if rol_filtro and rol_filtro != 'all':
        usuarios_con_rol = RoleUser.objects.filter(
            role__name__iexact=rol_filtro
        ).values_list('id_usuario', flat=True)
        asistencias = asistencias.filter(id_usuario__id_usuario__in=usuarios_con_rol)

    asistencias = asistencias.order_by('-fecha', '-hora_entrada')

    registros = []
    resumen_fichas = {}
    resumen_fechas = {}
    estados = {'Con salida': 0, 'Sin salida': 0}

    for asistencia in asistencias:
        usuario = asistencia.id_usuario
        nombre = f"{getattr(usuario, 'nombre', '')} {getattr(usuario, 'apellido', '')}".strip()
        ficha = getattr(getattr(usuario, 'id_ficha', None), 'numero_ficha', 'Sin ficha')
        estado = 'Con salida' if asistencia.hora_salida else 'Sin salida'
        estados[estado] += 1

        registros.append({
            'documento': getattr(usuario, 'cedula', '-'),
            'nombre': nombre or '-',
            'ficha': ficha,
            'fecha': asistencia.fecha.strftime('%Y-%m-%d') if asistencia.fecha else '-',
            'entrada': asistencia.hora_entrada.strftime('%H:%M') if asistencia.hora_entrada else '-',
            'salida': asistencia.hora_salida.strftime('%H:%M') if asistencia.hora_salida else '-',
            'estado': estado,
        })

        # Resumen por ficha
        if ficha not in resumen_fichas:
            resumen_fichas[ficha] = {'total': 0, 'con_salida': 0, 'sin_salida': 0}
        resumen_fichas[ficha]['total'] += 1
        if asistencia.hora_salida:
            resumen_fichas[ficha]['con_salida'] += 1
        else:
            resumen_fichas[ficha]['sin_salida'] += 1

        # Resumen por fecha (tendencia diaria)
        if asistencia.fecha:
            fecha_key = asistencia.fecha.strftime('%Y-%m-%d')
            if fecha_key not in resumen_fechas:
                resumen_fechas[fecha_key] = {'ingresos': 0, 'con_salida': 0, 'sin_salida': 0}
            resumen_fechas[fecha_key]['ingresos'] += 1
            if asistencia.hora_salida:
                resumen_fechas[fecha_key]['con_salida'] += 1
            else:
                resumen_fechas[fecha_key]['sin_salida'] += 1

    fichas = []
    for ficha_key, data in sorted(resumen_fichas.items(), key=lambda item: str(item[0])):
        pct = round((data['con_salida'] / data['total']) * 100, 2) if data['total'] else 0
        fichas.append({
            'nombre': ficha_key,
            'total': data['total'],
            'con_salida': data['con_salida'],
            'sin_salida': data['sin_salida'],
            'pct_con_salida': pct,
        })

    # Tendencia diaria: últimas 5 fechas encontradas (orden cronológico)
    tendencia = []
    for fecha_key in sorted(resumen_fechas.keys())[-5:]:
        data = resumen_fechas[fecha_key]
        tendencia.append({
            'fecha': fecha_key,
            'ingresos': data['ingresos'],
            'con_salida': data['con_salida'],
            'sin_salida': data['sin_salida'],
        })

    # Total máximo de ingresos en un día (para calcular el ancho de las barras)
    max_ingresos = max((t['ingresos'] for t in tendencia), default=1) or 1

    # Precalcular alturas de barras del gráfico (en px) para xhtml2pdf
    CHART_HEIGHT = 68
    import math
    chart_max_y = max(math.ceil(max_ingresos / 5) * 5, 5)
    for t in tendencia:
        t['con_salida_height'] = int((t['con_salida'] / chart_max_y) * CHART_HEIGHT) if chart_max_y else 0
        t['sin_salida_height'] = int((t['sin_salida'] / chart_max_y) * CHART_HEIGHT) if chart_max_y else 0
        t['con_salida_space'] = CHART_HEIGHT - t['con_salida_height']
        t['sin_salida_space'] = CHART_HEIGHT - t['sin_salida_height']

    # ── SVG bar chart pre-calculations ──
    max_val = max((t['ingresos'] for t in tendencia), default=1) or 1
    chart_h = 90  # altura usable del SVG (de y=10 a y=100)
    n = len(tendencia)
    step = 220 / max(n, 1)

    for i, t in enumerate(tendencia):
        x = 38 + i * step
        cs_h = round((t['con_salida'] / max_val) * chart_h)
        ss_h = round((t['sin_salida'] / max_val) * chart_h)
        t['bar_x']       = round(x)
        t['bar_x2']      = round(x + 16)
        t['con_salida_y'] = 100 - cs_h
        t['con_salida_h'] = max(cs_h, 1)
        t['sin_salida_y'] = 100 - ss_h
        t['sin_salida_h'] = max(ss_h, 1)
        t['bar_label_x']  = round(x + 14)
        t['fecha_short']  = t['fecha'][5:]  # "MM-DD"

    # ── Generar HTML del gráfico en Python (evita Django vars dentro de CSS) ──
    from django.utils.safestring import mark_safe
    chart_parts = ['<table style="border-collapse:collapse;width:100%;"><tr>']
    for t in tendencia:
        cs_sp = t['con_salida_space']
        cs_h2 = max(t['con_salida_height'], 1)
        ss_sp = t['sin_salida_space']
        ss_h2 = max(t['sin_salida_height'], 1)
        chart_parts.append(
            f'<td style="border:none;padding:0 1px;">'
            f'<table style="border-collapse:collapse;border:none;width:12px;">'
            f'<tr><td style="border:none;height:{cs_sp}px;background:#ffffff;width:12px;"></td></tr>'
            f'<tr><td style="border:none;height:{cs_h2}px;background:#1b6b3a;width:12px;"></td></tr>'
            f'</table></td>'
            f'<td style="border:none;padding:0 4px 0 0;">'
            f'<table style="border-collapse:collapse;border:none;width:12px;">'
            f'<tr><td style="border:none;height:{ss_sp}px;background:#ffffff;width:12px;"></td></tr>'
            f'<tr><td style="border:none;height:{ss_h2}px;background:#b0bec5;width:12px;"></td></tr>'
            f'</table></td>'
        )
    chart_parts.append('</tr><tr>')
    for t in tendencia:
        fs = t['fecha_short']
        chart_parts.append(
            f'<td colspan="2" style="border:none;border-top:1.5px solid #b0bec5;'
            f'text-align:center;font-size:5.5pt;color:#6b7b8c;padding-top:2px;">{fs}</td>'
        )
    chart_parts.append('</tr></table>')
    chart_html = mark_safe(''.join(chart_parts))

    fecha_actual = timezone.localtime(timezone.now()).strftime('%d/%m/%Y - %H:%M')
    total = len(registros)
    pct_con_salida = round((estados['Con salida'] / total) * 100, 2) if total else 0
    pct_sin_salida = round((estados['Sin salida'] / total) * 100, 2) if total else 0

    # Filtros para mostrar en el PDF
    filtros_display = {
        'ficha': request.GET.get('ficha') or 'Todas',
        'documento': request.GET.get('documento') or 'Todos',
        'fecha': request.GET.get('fecha') or 'Todas',
        'entrada': request.GET.get('hora_entrada') or 'Todas',
        'salida': request.GET.get('hora_salida') or 'Todas',
    }

    context = {
        'fecha_actual': fecha_actual,
        'total': total,
        'presentes': estados['Con salida'],
        'con_salida': estados['Con salida'],
        'sin_salida': estados['Sin salida'],
        'pct_con_salida': pct_con_salida,
        'pct_sin_salida': pct_sin_salida,
        'fichas': fichas,
        'registros': registros,
        'tendencia': tendencia,
        'max_ingresos': max_ingresos,
        'chart_height': CHART_HEIGHT,
        'chart_max_y': chart_max_y,
        'filtros_display': filtros_display,
        'tendencia_max': max_val,
        'tendencia_y4': max_val,
        'tendencia_y3': round(max_val * 0.75),
        'tendencia_y2': round(max_val * 0.5),
        'tendencia_y1': round(max_val * 0.25),
        'chart_html': chart_html,
    }

    # Buscar logo en la carpeta indicada por el usuario: apps/reporte_monitoreo/static/imagen logo sena
    logo_path = None
    try:
        candidate_folders = [
            os.path.join(settings.BASE_DIR, 'apps', 'reporte_monitoreo', 'static', 'imagen logo sena'),
            os.path.join(settings.BASE_DIR, 'apps', 'reporte_monitoreo', 'coordinador', 'static', 'imagen logo sena'),
            os.path.join(settings.BASE_DIR, 'apps', 'reporte_monitoreo', 'coordinador', 'static', 'img'),
        ]
        for imagen_folder in candidate_folders:
            if os.path.isdir(imagen_folder):
                # Prefer a file named like the one the user has
                preferred = os.path.join(imagen_folder, 'logoSenaNaranja.png')
                if os.path.exists(preferred):
                    logo_path = preferred
                    break
                for fname in os.listdir(imagen_folder):
                    if fname.lower().endswith(('.png', '.jpg', '.jpeg', '.gif', '.svg')):
                        logo_path = os.path.join(imagen_folder, fname)
                        break
            if logo_path:
                break
    except Exception:
        logo_path = None

    # xhtml2pdf requires file:// absolute paths for local images
    if logo_path:
        # keep file:// path
        logo_path = 'file://' + logo_path.replace('\\', '/')
        # también preparar data URI en base64 para asegurar inclusión en xhtml2pdf
        try:
            file_path_real = logo_path.replace('file://', '')
            with open(file_path_real, 'rb') as f:
                data = f.read()
            mime = 'image/png'
            if file_path_real.lower().endswith('.jpg') or file_path_real.lower().endswith('.jpeg'):
                mime = 'image/jpeg'
            elif file_path_real.lower().endswith('.svg'):
                mime = 'image/svg+xml'
            logo_data = 'data:' + mime + ';base64,' + base64.b64encode(data).decode('utf-8')
        except Exception:
            logo_data = None
    else:
        logo_data = None

    context['logo_path'] = logo_path
    context['logo_data'] = logo_data

    # Generar PDF usando xhtml2pdf si está disponible
    try:
        from xhtml2pdf import pisa
    except Exception:
        return HttpResponse('La librería xhtml2pdf no está disponible en el entorno.', status=500)

    html_string = render_to_string('reporte_sede.html', context, request=request)
    response = HttpResponse(content_type='application/pdf')
    response['Content-Disposition'] = 'attachment; filename="reporte_asistencia_sede.pdf"'
    pdf_buffer = BytesIO()
    pdf_status = pisa.CreatePDF(html_string, dest=pdf_buffer, encoding='utf-8')
    if pdf_status.err:
        return HttpResponse('No se pudo generar el PDF del reporte.', status=500)

    response.write(pdf_buffer.getvalue())
    return response


@login_required
def justificaciones(request):
    """
    Vista para listar justificaciones con filtros
    """
    # Obtener filtros de la URL
    search = request.GET.get('search', '').strip()
    estado = request.GET.get('estado', 'all')
    
    # Query base
    justificaciones = Justificacion.objects.select_related(
        'id_asistencia_ambiente',
        'id_asistencia_ambiente__id_usuario',
        'id_asistencia_ambiente__id_usuario__id_ficha'
    ).all().order_by('-fecha', '-id_justificacion')
    
    # Aplicar filtros
    if search:
        justificaciones = justificaciones.filter(
            Q(id_asistencia_ambiente__id_usuario__nombre__icontains=search) |
            Q(id_asistencia_ambiente__id_usuario__apellido__icontains=search) |
            Q(id_asistencia_ambiente__id_usuario__cedula__icontains=search) |
            Q(motivo__icontains=search)
        )
    
    if estado != 'all':
        justificaciones = justificaciones.filter(estado=estado)
    
    # Calcular KPIs
    total = justificaciones.count()
    pendientes = justificaciones.filter(estado='Pendiente').count()
    aprobadas = justificaciones.filter(estado='Aprobado').count()
    rechazadas = justificaciones.filter(estado='Rechazado').count()
    
    # Paginación
    paginator = Paginator(justificaciones, 20)
    page_number = request.GET.get('page', 1)
    page_obj = paginator.get_page(page_number)
    
    context = {
        'justificaciones': page_obj,
        'total': total,
        'pendientes': pendientes,
        'aprobadas': aprobadas,
        'rechazadas': rechazadas,
        'filtros': {
            'search': search,
            'estado': estado,
        }
    }
    
    return render(request, 'justificaciones.html', context)


@login_required
@require_http_methods(["POST"])
def procesar_justificacion(request):
    """
    Vista para aprobar o rechazar una justificación
    """
    justificacion_id = request.POST.get('justificacion_id')
    accion = request.POST.get('accion')
    observaciones = request.POST.get('observaciones', '')
    
    try:
        justificacion = Justificacion.objects.select_related(
            'id_asistencia_ambiente'
        ).get(id_justificacion=justificacion_id)
        
        if accion == 'aprobar':
            justificacion.estado = 'Aprobado'
            
            if justificacion.id_asistencia_ambiente:
                justificacion.id_asistencia_ambiente.estado_asistencia = 'justificada'
                justificacion.id_asistencia_ambiente.save()
                
            messages.success(request, '✅ Justificación aprobada')
            
        elif accion == 'rechazar':
            justificacion.estado = 'Rechazado'
            messages.success(request, '❌ Justificación rechazada')
        
        if observaciones:
            justificacion.observaciones = observaciones
            
        justificacion.save()
        
    except Justificacion.DoesNotExist:
        messages.error(request, 'Justificación no encontrada')
    
    return redirect('coordinador:justificaciones')


@login_required
def detalle_justificacion(request, id):
    """
    Vista para ver detalle de una justificación (opcional)
    """
    try:
        justificacion = Justificacion.objects.select_related(
            'id_asistencia_ambiente',
            'id_asistencia_ambiente__id_usuario',
            'id_asistencia_ambiente__id_usuario__id_ficha',
            'id_asistencia_ambiente__id_competencia'
        ).get(id_justificacion=id)
        
        context = {
            'justificacion': justificacion
        }
        return render(request, 'detalle_justificacion.html', context)
        
    except Justificacion.DoesNotExist:
        messages.error(request, 'Justificación no encontrada')
        return redirect('coordinador:justificaciones')
    


@login_required
def crear_novedad(request):
    return render(request, 'coordinador/crear_novedad.html')

@login_required
def reportes(request):
    return render(request, 'coordinador/reportes.html')

@login_required
def mi_perfil(request):
    return render(request, 'coordinador/mi_perfil.html')

from django.http import HttpResponse
from django.template.loader import render_to_string
from xhtml2pdf import pisa
import io

def reporte_pdf(request):
    context = {
        'total': 47,
        'fecha_actual': '21 de abril de 2026',
        'asistio': 29,
        'inasistio': 8,
        'justificada': 10,
        'pct_asistio': 61.7,
        'pct_inasistio': 17.0,
        'pct_justificada': 21.3,
        'filtros_display': {
            'ficha': 'Todas las Fichas',
            'documento': 'Todos',
            'fecha': 'Todas',
            'estado': 'Todos',
            'jornada': 'Todas las Jornadas',
        },
        'registros': [...],
        'logo_data': None,
    }

    html = render_to_string('reportes/reporte_asistencia_xhtml2pdf.html', context)
    buffer = io.BytesIO()
    pisa.CreatePDF(html, dest=buffer, encoding='utf-8')

    response = HttpResponse(buffer.getvalue(), content_type='application/pdf')
    response['Content-Disposition'] = 'inline; filename="reporte_asistencia.pdf"'
    return response