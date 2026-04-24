from django.db import models
from apps.login.models import Usuarios
from django.contrib.auth.models import User

# Create your models here.



class AsistenciaSede(models.Model):
    # Usamos el nombre exacto de la columna PK en tu DB
    id_asistencia = models.AutoField(primary_key=True)
    usuario = models.ForeignKey(
        'Usuario', 
        on_delete=models.CASCADE, 
        db_column='id_usuario', # Nombre de la columna real en MySQL
        related_name='asistencias'
    )
    fecha = models.DateField()
    hora_entrada = models.TimeField(null=True, blank=True)
    hora_salida = models.TimeField(null=True, blank=True)
    estado_asistencia = models.CharField(max_length=255)
    id_instructor = models.BigIntegerField(null=True, blank=True)

    class Meta:
        db_table = 'asistencia_sede' # Nombre real en MySQL
        managed = False
    def __str__(self):
        return f"{self.usuario} - {self.fecha}"
    

class Usuario(models.Model):
    id_usuario = models.AutoField(primary_key=True)
    cedula = models.CharField(max_length=255)
    correo = models.CharField(max_length=255)
    nombre = models.CharField(max_length=255)
    apellido = models.CharField(max_length=255)
    telefono = models.CharField(max_length=255)
    estado = models.CharField(max_length=255)
    
    # Si 'huella_registrada' NO es una columna en MySQL, BORRA esta línea:
    # huella_registrada = models.BooleanField(default=False) 

    class Meta:
        db_table = 'usuarios'
        managed = False
        


class Huella(models.Model):
    id_huella = models.AutoField(primary_key=True)
    datos_huella_dactilar = models.TextField()
    fecha_registro = models.DateTimeField(auto_now_add=True)
    
    # ELIMINA la línea que dice: id_usuario = models.ForeignKey(Usuarios, ...)
    
    # MANTÉN solo esta:
    usuario = models.ForeignKey(
        'Usuario', 
        on_delete=models.CASCADE, 
        db_column='id_usuario', 
        related_name='registros_huella'
    )
    tiene_huella = models.BooleanField(default=False)
    
    class Meta:
        db_table = 'huella'
        managed = False # Esto es clave: Django no tocará tu tabla de MySQL

class AsistenciaAmbiente(models.Model):
    id_asistencia_ambiente = models.AutoField(primary_key=True)
    usuario = models.ForeignKey(
        'Usuario', 
        on_delete=models.CASCADE, 
        db_column='id_usuario', 
        related_name='asistencias_ambiente'
    )
    id_instructor = models.IntegerField(null=True, blank=True)
    ficha = models.ForeignKey('Ficha', on_delete=models.CASCADE, db_column='id_ficha', null=True, blank=True)
    
    # --- ESTOS CAMPOS NO EXISTEN EN TU MYSQL, COMENTALOS TODOS: ---
    # coordinacion = models.CharField(max_length=100)
    # programa = models.CharField(max_length=100)
    # id_competencia = models.IntegerField(null=True, blank=True)
    # hora = models.TimeField(null=True, blank=True)  # <--- ESTE ES EL ERROR ACTUAL
    # fecha = models.DateField() # Si también te dio error de 'fecha', coméntalo.
    
    estado_asistencia = models.CharField(max_length=20)
    
    class Meta:
        db_table = 'asistencia_ambiente'
        managed = False
        
    def __str__(self):
        return f"{self.id_usuario} - {self.fecha}"
    

class registro_actividad(models.Model):
    id_registro_actividad = models.AutoField(primary_key=True)
    id_usuario = models.IntegerField()
    actividad = models.CharField(max_length=255)
    fecha = models.DateField()
    hora = models.TimeField(null=True, blank=True)
    tipo_accion = models.CharField(max_length=50)
    descripcion = models.TextField()

    def __str__(self):
        return f"{self.id_usuario} - {self.actividad} - {self.fecha}"
    
    
class Role(models.Model):
    id = models.BigAutoField(primary_key=True)
    name = models.CharField(max_length=255)

    class Meta:
        db_table = 'roles'
        managed = False

class RoleUser(models.Model):
    # Tabla intermedia manual
    id_usuario = models.IntegerField()
    role_id = models.BigIntegerField()

    class Meta:
        db_table = 'role_user'
        managed = False
        
    
class Ficha(models.Model):
    id_ficha = models.AutoField(primary_key=True)
    numero_ficha = models.CharField(max_length=50)
    fecha = models.CharField(max_length=255)
    estado = models.CharField(max_length=255)
    id_programa = models.IntegerField()
    id_jornada = models.IntegerField()

    class Meta:
        db_table = 'ficha'
        managed = False

    def __str__(self):
        return self.numero_ficha