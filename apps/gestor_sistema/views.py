from aiohttp import request
from django.shortcuts import render, redirect
from django.http import HttpResponse, JsonResponse

from apps.reporte_monitoreo.coordinador.models import AsistenciaAmbiente, AsistenciaSede
from .models import AsistenciaSede, Usuario, AsistenciaAmbiente, Huella, Role, RoleUser
from .hikvision_service import enviar_usuario_hikvision, procesar_eventos, registrar_huella_hikvision
from datetime import date, datetime, time
from .models import Huella
from apps.login.models import Usuarios
from django.contrib.auth.decorators import login_required
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
import csv, pandas as pd
from django.contrib import messages
from django.http import HttpResponseRedirect
from django.urls import reverse
from django.shortcuts import get_object_or_404,redirect
from django.core.cache import cache
import time

#from apps.gestion_asistencia_justificacion import Instructor, Competencia
@login_required
def panel_admin(request):
    # 1. MANTENEMOS TU LÓGICA DE CSV (Igual que antes)
    if request.method == "POST" and request.FILES.get('archivo_csv'):
        csv_file = request.FILES['archivo_csv']
        if not csv_file.name.endswith('.csv'):
            messages.error(request, 'El archivo debe ser un formato CSV.')
            return HttpResponseRedirect(reverse('gestor_sistema:panel_admin'))

        decoded_file = csv_file.read().decode('utf-8').splitlines()
        reader = csv.DictReader(decoded_file)
        
        creados = 0
        for row in reader:
            try:
                # Aquí podrías asignar un rol por defecto si el CSV no lo trae
                Usuario.objects.create(
                    cedula=row['cedula'],
                    nombre=row['nombre'],
                    apellido=row['apellido'],
                    correo=row['correo'],
                    estado='Activo'
                )
                creados += 1
            except Exception as e:
                print(f"Error: {e}")
        
        if creados > 0:
            messages.success(request, f'Se crearon {creados} usuarios.')
        return HttpResponseRedirect(reverse('gestor_sistema:panel_admin'))

    # 2. MANTENEMOS TU LÓGICA DE CREACIÓN INDIVIDUAL + HIKVISION
    if request.method == "POST":
        cedula = request.POST.get('cedula')
        nombre = request.POST.get('nombre')
        apellido = request.POST.get('apellido')
        correo = request.POST.get('correo')
        
        usuario = Usuario.objects.create(
            cedula=cedula,
            nombre=nombre,
            apellido=apellido,
            correo=correo,
            estado='Activo'
        )
        
        # MANTENEMOS HIKVISION
        enviar_usuario_hikvision(usuario)
        return redirect(request.path)

    # --- AQUÍ VA EL PASO 3 (LA PARTE NUEVA) ---
    # Cambiamos Usuario.objects.all() por esta consulta SQL para ver el nombre del rol
    query = """
        SELECT u.*, r.name as nombre_rol 
        FROM usuarios u
        LEFT JOIN role_user ru ON u.id_usuario = ru.id_usuario
        LEFT JOIN roles r ON ru.role_id = r.id
    """
    usuarios_con_roles = Usuario.objects.raw(query)
    
    # Traemos los roles para el select del formulario
    roles_disponibles = Role.objects.all() 

    return render(request, 'gestor_sistema/panel_admin.html', {
        'usuarios': usuarios_con_roles,
        'roles': roles_disponibles
    })
    
    
@csrf_exempt
def registrar_huella(request, id_usuario):
    if request.method == 'POST':
        try:
            # 1. Buscar el usuario en la BD de Django
            usuario = Usuario.objects.get(id_usuario=id_usuario)

            # 2. Sincronizar con Hikvision
            # Esto asegura que el empleado exista en el lector antes de pedir la huella
            enviar_usuario_hikvision(usuario)
            
            # Pausa necesaria: evita que el lector bloquee la conexión (WinError 10061)
            time.sleep(1) 

            # 3. Mandar orden de captura al lector
            status_huella = registrar_huella_hikvision(usuario)
            
            if status_huella == 200:
                # 4. GUARDAR EN TU TABLA 'huella'
                # Usamos update_or_create para actualizar si el usuario ya tenía un registro
                Huella.objects.update_or_create(
                    id_usuario=usuario,
                    defaults={
                        'datos_huella_dactilar': 'REGISTRADA_EN_LECTOR_HIK',
                        'fecha_registro': timezone.now(),
                        'tiene_huella': 1  # Tinyint(1) en MySQL
                    }
                )
                return JsonResponse({
                    'status': 'success', 
                    'mensaje': f'¡Lector listo para {usuario.nombre}! Pon tu dedo 3 veces.'
                })
            else:
                return JsonResponse({
                    'error': f'El lector rechazó la orden. Código: {status_huella}'
                }, status=400)

        except Usuario.DoesNotExist:
            return JsonResponse({'error': 'Usuario no encontrado en la base de datos'}, status=404)
        except Exception as e:
            # Captura errores de conexión o de lógica para evitar el Error 500
            return JsonResponse({'error': f'Error de sistema: {str(e)}'}, status=500)
        
def dashboard(request):
    # Cálculos para las cards de resumen
    total_usuarios = Usuario.objects.count()
    usuarios_activos = Usuario.objects.filter(estado='Activo').count()
    ingresos_hoy = AsistenciaSede.objects.filter(fecha=date.today()).count()
    ambientes_hoy = AsistenciaAmbiente.objects.filter(fecha=date.today()).count()

    context = {
        'total_usuarios': total_usuarios,
        'usuarios_activos': usuarios_activos,
        'ingresos_hoy': ingresos_hoy,
        'ambientes_hoy': ambientes_hoy,
        'fecha_actual': date.today(),
    }
    return render(request, 'gestor_sistema/dashboard.html', context)

# apps/gestor_sistema/views.py
def monitoreo_huellas(request):
    return render(request, 'gestor_sistema/monitoreo.html')

def descargar_reporte_sede(request):
    # Crear la respuesta HTTP con el tipo de contenido CSV
    response = HttpResponse(content_type='text/csv')
    response['Content-Disposition'] = 'attachment; filename="reporte_asistencia_sede.csv"'

    writer = csv.writer(response)
    # Cabeceras del CSV
    writer.writerow(['Cedula', 'Nombre Completo', 'Fecha', 'Hora Ingreso', 'Hora Salida'])

    # Obtener datos y escribir filas
    asistencias = AsistenciaSede.objects.all()
    for a in asistencias:
        writer.writerow([a.usuario.cedula, a.usuario.nombre, a.fecha, a.hora_entrada, a.hora_salida])

    return response

def verificar_ultima_huella(request):
    # Intentamos obtener los datos que el comando 'escuchar_huella' puso en el cache
    data = cache.get('ultima_huella')
    
    if data:
        # Una vez que lo leemos, lo borramos para que no se repita en la pantalla
        cache.delete('ultima_huella')
        return JsonResponse(data)
    
    # Si no hay nada nuevo en el cache, seguimos esperando
    return JsonResponse({'status': 'esperando'})

def asistencia_ambiente(request):
    datos = AsistenciaAmbiente.objects.all().select_related('usuario')
    print(f"DEBUG AMBIENTE: {datos.count()} registros encontrados")
    
    return render(request, 'gestor_sistema/asistencia_ambiente.html', {
        'asistencias': datos
    })

def asistencia_sede(request): # Cambia 'self' por 'request'
    # Traemos todos los registros de la tabla
    datos = AsistenciaSede.objects.all().order_by('-fecha', '-hora_entrada') # Ordenamos por fecha y hora de ingreso descendente
    
    # Debug opcional: imprime en la consola cuántos registros encontró
    print(f"Registros encontrados: {datos.count()}") 
    
    return render(request, 'gestor_sistema/asistencia_sede.html', {'asistencias': datos})

def exportar_asistencia_csv(request):
    # 1. Preparamos el archivo
    response = HttpResponse(content_type='text/csv')
    response['Content-Disposition'] = 'attachment; filename="reporte_asistencia.csv"'
    
    writer = csv.writer(response)
    # 2. Escribimos la fila de encabezados
    writer.writerow(['Documento', 'Nombre', 'Fecha', 'Ingreso', 'Salida'])
    
    # 3. Obtenemos los datos de la BD
    asistencias = AsistenciaSede.objects.all().select_related('usuario')
    
    for a in asistencias:
        writer.writerow([
            a.usuario.cedula, 
            f"{a.usuario.nombre} {a.usuario.apellido}", 
            a.fecha, 
            a.hora_entrada, 
            a.hora_salida
        ])
    
    return response

def reportes(request):
    # Por ahora solo renderiza la plantilla o un mensaje
    return render(request, 'gestor_sistema/reportes.html')

def registro_view(request):
    # Aquí puedes implementar la lógica para mostrar el registro de actividades
    return render(request, 'gestor_sistema/registro_actividad.html')

def perfil_view(request):
    # Aquí puedes implementar la lógica para mostrar el perfil del usuario
    return render(request, 'gestor_sistema/mi_perfil.html')

def crear_usuario(request):
    if request.method == 'POST':
        # 1. Capturar datos del formulario
        cedula = request.POST.get('cedula')
        nombre = request.POST.get('nombre')
        apellido = request.POST.get('apellido')
        correo = request.POST.get('correo')
        telefono = request.POST.get('telefono') # Asegúrate que el input tenga name="telefono"
        
        try:
            # 2. Guardar en MySQL
            usuario = Usuario.objects.create(
                cedula=cedula,
                nombre=nombre,
                apellido=apellido,
                correo=correo,
                telefono=telefono,
                estado='Activo'
            )

            # 3. Sincronizar con el lector Hikvision
            enviar_usuario_hikvision(usuario)

            messages.success(request, f"Usuario {nombre} creado y sincronizado correctamente.")
        except Exception as e:
            messages.error(request, f"Error al guardar: {str(e)}")
            
        return redirect('gestor_sistema:panel_admin')
    
    return redirect('gestor_sistema:panel_admin')

def exportar_ambientes_excel(request):
    # 1. Traemos la asistencia con los nombres de campo correctos (doble guion bajo)
    # Nota: No puedes usar ':' dentro de .values(). Se hace después en Pandas.
    asistencia = AsistenciaAmbiente.objects.all().values(
        'usuario__nombre',
        'usuario__apellido',
        'id_instructor',
        'estado_asistencia'
        # 'fecha'  <-- Si tu modelo NO tiene este campo, déjalo comentado para evitar errores
    )
    
    # Convertimos a DataFrame
    df = pd.DataFrame(list(asistencia))

    if df.empty:
        return HttpResponse("No hay datos para exportar", status=404)

    # 2. Corregimos los nombres para crear la columna 'Aprendiz'
    # Django entrega 'usuario__nombre', por eso usamos doble guion bajo aquí:
    df['Aprendiz'] = df['usuario__nombre'] + ' ' + df['usuario__apellido']

    # 3. Selección final de columnas
    # IMPORTANTE: Solo incluye 'fecha' si existe en el modelo y está en .values()
    # Por ahora la quito de la lista para que no te dé error, ya que antes falló ahí.
    columnas_finales = ['Aprendiz', 'id_instructor', 'estado_asistencia']
    df = df[columnas_finales]

    # 4. Renombramos las columnas para el Excel final
    df.columns = ['Aprendiz', 'ID Instructor', 'Estado']

    # 5. Respuesta Excel
    response = HttpResponse(
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )
    response['Content-Disposition'] = 'attachment; filename="asistencia_ambientes.xlsx"'
    
    # Usamos context manager para asegurar que se escriba bien
    with pd.ExcelWriter(response, engine='openpyxl') as writer:
        df.to_excel(writer, index=False)

    return response


def sincronizar_asistencia(request):
    procesar_eventos()
    return JsonResponse({"mensaje": "Asistencia sincronizada"})

from django.db import connections

def crear_usuario(request):
    if request.method == 'POST':
        cedula = request.POST.get('cedula')
        nombre = request.POST.get('nombre')
        apellido = request.POST.get('apellido')
        correo = request.POST.get('correo')
        role_id = request.POST.get('role_id') # Ahora recibimos el ID del rol (2, 3, 5, etc.)

        try:
            # 1. Crear el usuario
            nuevo_usuario = Usuario.objects.create(
                cedula=cedula,
                nombre=nombre,
                apellido=apellido,
                correo=correo,
                estado='Activo'
            )

            # 2. Asignar el Rol en la tabla role_user usando SQL directo 
            # (ya que la tabla no tiene una PK clara para Django)
            with connections['default'].cursor() as cursor:
                cursor.execute(
                    "INSERT INTO role_user (id_usuario, role_id) VALUES (%s, %s)",
                    [nuevo_usuario.id_usuario, role_id]
                )

            messages.success(request, "Usuario y rol creados correctamente.")
        except Exception as e:
            messages.error(request, f"Error: {e}")
            
    return redirect('gestor_sistema:panel_admin')

def desactivar_usuario(request, id_usuario):
    # Buscamos al usuario por su ID interno de la base de datos
    usuario = get_object_or_404(Usuario, id_usuario=id_usuario)
    
    # Cambiamos el estado en lugar de eliminar
    usuario.estado = 'Inactivo'
    usuario.save()
    
    messages.warning(request, f"El usuario {usuario.nombre} ha sido desactivado correctamente.")
    return redirect('gestor_sistema:panel_admin')


# Función para activar (Inverso a desactivar)
@login_required
def activar_usuario(request, id_usuario):
    usuario = get_object_or_404(Usuario, id_usuario=id_usuario)
    usuario.estado = 'Activo'
    usuario.save()
    messages.success(request, f"El usuario {usuario.nombre} ha sido activado.")
    return redirect('gestor_sistema:panel_admin')

# Función para editar
@login_required
def editar_usuario(request, id_usuario):
    usuario = get_object_or_404(Usuario, id_usuario=id_usuario)
    if request.method == "POST":
        usuario.cedula = request.POST.get('cedula')
        usuario.nombre = request.POST.get('nombre')
        usuario.apellido = request.POST.get('apellido')
        usuario.correo = request.POST.get('correo')
        usuario.save()
        
        # Actualizar el rol en la tabla intermedia
        role_id = request.POST.get('role_id')
        with connections['default'].cursor() as cursor:
            cursor.execute(
                "UPDATE role_user SET role_id = %s WHERE id_usuario = %s",
                [role_id, id_usuario]
            )
            
        messages.success(request, "Usuario actualizado correctamente.")
        return redirect('gestor_sistema:panel_admin')
    
    # Si es GET, podrías devolver un JSON con los datos para un modal
    return redirect('gestor_sistema:panel_admin')