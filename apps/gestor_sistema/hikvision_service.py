from datetime import datetime
from urllib import response
from requests.auth import HTTPBasicAuth, HTTPDigestAuth
import requests
import json
from .models import Usuario, Huella
from django.core.cache import cache
from django.utils import timezone
import time
from apps.reporte_monitoreo.coordinador.models import AsistenciaAmbiente
IP = "192.168.1.13"
USER = "admin"
PASS = "Dilan1105"

def enviar_usuario_hikvision(usuario):
    url = f"http://192.168.1.13/ISAPI/AccessControl/UserInfo/Record?format=json"
    
    # Formato de fecha estricto: YYYY-MM-DDTHH:mm:ss
    # Eliminamos el modo de verificación complejo por ahora para asegurar compatibilidad
    data = {
        "UserInfo": {
            "employeeNo": str(usuario.id_usuario),
            "name": "User" + str(usuario.id_usuario),
            "userType": "normal",
            "Valid": {
                "enable": True,
                "beginTime": "2026-01-01T00:00:00",
                "endTime": "2030-12-31T23:59:59"
            }
        }
    }

    try:
        response = requests.post(
            url,
            json=data,
            auth=HTTPDigestAuth(USER, PASS),
            timeout=10
        )
        if response.status_code == 200 or "deviceUserAlreadyExist" in response.text:
            print("✅ El usuario ya existe o se creó con éxito. Pasando a la huella...")
            return 200  # Forzamos el 200 para que el flujo siga
        
        print(f"--- PRUEBA DE FORMATO ESTRICTO ---")
        print(f"Status: {response.status_code}")
        print(f"Respuesta: {response.text}")
        
        return response.status_code
    except Exception as e:
        print(f"Error: {e}")
        return 500
    
def registrar_huella_hikvision(usuario):
    # La URL correcta para la mayoría de modelos K1T
    url = f"http://{IP}/ISAPI/AccessControl/CaptureFingerPrint?format=json"

    # Estructura JSON estricta
    payload = {
        "CaptureFingerPrintCond": {
            "fingerPrintChannel": 1,
            "dispatchMode": "all",
            "employeeNo": str(usuario.cedula), # <--- IMPORTANTE: Cédula
            "fingerNo": 1,
            "cardReaderNo": 1,
            "repeatTime": 2, # Veces que debe poner el dedo
            "checkFingerPrint": False
        }
    }

    response = requests.post(
        url,
        json=payload,
        auth=HTTPDigestAuth(USER, PASS),
        timeout=30
    )
    return response.status_code


def iniciar_registro_huella(cedula):
    url = f"http://{IP}/ISAPI/AccessControl/CaptureFingerPrint"

    payload = f"""
    <CaptureFingerPrint version="2.0" xmlns="http://www.isapi.org/ver20/XMLSchema">
        <employeeNo>{cedula}</employeeNo>
    </CaptureFingerPrint>
    """

    response = requests.post(
        url,
        data=payload,
        auth=HTTPBasicAuth(USER, PASS),
        headers={"Content-Type": "application/xml"}
    )
    
    return response.text


def obtener_eventos():
    url = f"http://{IP}/ISAPI/AccessControl/AcsEvent?format=json"

    payload = {
        "AcsEventCond": {
            "searchID": "1",
            "searchResultPosition": 0,
            "maxResults": 30,
            "major": 0,
            "minor": 0,
            "startTime": "2026-01-01T00:00:00Z",
            "endTime": datetime.now().strftime("%Y-%m-%dT%H:%M:%SZ")
        }
    }

    response = requests.post(
        url,
        json=payload,
        auth=HTTPDigestAuth(USER, PASS),
        headers={"Content-Type": "application/json"},
        timeout=10
    )

    if response.status_code == 200:
        return response.json()
    else:
        print("ERROR EVENTOS:", response.text)
        return {}


def procesar_eventos():
    data = obtener_eventos()

    if "AcsEvent" not in data:
        # print("No hay eventos") # Opcional: comentar para limpiar consola
        return

    eventos = data["AcsEvent"].get("InfoList", [])

    for evento in eventos:
        documento = evento.get("employeeNoString")
        fecha_hora = evento.get("time")

        if not documento: continue

        try:
            usuario = Usuario.objects.get(cedula=documento)

            # Evitar duplicados en la base de datos
            asistencia, creado = AsistenciaAmbiente.objects.get_or_create(
                usuario=usuario,
                fecha_hora=fecha_hora,
                defaults={'tipo': definir_tipo(usuario)}
            )

            if creado:
                print(f"✔ Guardado: {usuario.nombre} - {asistencia.tipo}")
                
                # --- AQUÍ ESTÁ EL TRUCO PARA LA WEB ---
                # Guardamos la info en el cache por 10 segundos
                info_para_web = {
                    'status': 'detectado',
                    'nombre': f"{usuario.nombre} {usuario.apellido}",
                    'rol': "Aprendiz", # O el campo que tengas
                    'hora': datetime.now().strftime("%H:%M:%S")
                }
                cache.set('ultima_huella', info_para_web, 20) # Se guarda por 20 segundos

        except Usuario.DoesNotExist:
            print(f"Usuario no existe en DB: {documento}")

def definir_tipo(usuario):
    hoy = datetime.now().date()

    registros = AsistenciaAmbiente.objects.filter(
        usuario=usuario,
        fecha_hora__date=hoy
    ).count()

    if registros == 0:
        return "Entrada"
    else:
        return "Salida"