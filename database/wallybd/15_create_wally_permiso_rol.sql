/*
    WallyAgent 4.0
    Script 15 - Crear tabla dbo.WallyPermisoRol y sembrado inicial.
*/

USE WallyBD;
GO

IF OBJECT_ID('dbo.WallyPermisoRol', 'U') IS NULL
BEGIN
    CREATE TABLE dbo.WallyPermisoRol (
        Rol VARCHAR(30) NOT NULL,
        Pagina VARCHAR(100) NOT NULL,
        ActualizadoPor VARCHAR(100) NULL,
        FechaActualizacion DATETIME NOT NULL DEFAULT GETDATE(),
        CONSTRAINT PK_WallyPermisoRol PRIMARY KEY (Rol, Pagina)
    );
    PRINT 'Tabla dbo.WallyPermisoRol creada.';
END
ELSE
BEGIN
    PRINT 'La tabla dbo.WallyPermisoRol ya existe.';
END;
GO

-- Sembrado inicial de permisos para Encargado Tienda
IF NOT EXISTS (SELECT 1 FROM dbo.WallyPermisoRol WHERE Rol = 'Encargado Tienda')
BEGIN
    INSERT INTO dbo.WallyPermisoRol (Rol, Pagina, ActualizadoPor)
    VALUES 
        ('Encargado Tienda', 'Resumen Ventas', 'SYSTEM_BOOTSTRAP'),
        ('Encargado Tienda', 'Asesores', 'SYSTEM_BOOTSTRAP'),
        ('Encargado Tienda', 'Gerencia Asesores', 'SYSTEM_BOOTSTRAP'),
        ('Encargado Tienda', 'Diagnostico 360° Tienda', 'SYSTEM_BOOTSTRAP'),
        ('Encargado Tienda', 'Existencias', 'SYSTEM_BOOTSTRAP');
    PRINT 'Permisos iniciales para "Encargado Tienda" sembrados.';
END;
GO

-- Sembrado inicial de permisos para Propietario (Sin Acceso a Configuración ni Entrenamiento)
IF NOT EXISTS (SELECT 1 FROM dbo.WallyPermisoRol WHERE Rol = 'Propietario')
BEGIN
    INSERT INTO dbo.WallyPermisoRol (Rol, Pagina, ActualizadoPor)
    VALUES 
        ('Propietario', 'Resumen Ventas', 'SYSTEM_BOOTSTRAP'),
        ('Propietario', 'Asesores', 'SYSTEM_BOOTSTRAP'),
        ('Propietario', 'Gerencia Asesores', 'SYSTEM_BOOTSTRAP'),
        ('Propietario', 'Gerencia Financiera', 'SYSTEM_BOOTSTRAP'),
        ('Propietario', 'Gerencia Producto', 'SYSTEM_BOOTSTRAP'),
        ('Propietario', 'Diagnostico 360° Tienda', 'SYSTEM_BOOTSTRAP'),
        ('Propietario', 'Rotacion Derivada', 'SYSTEM_BOOTSTRAP'),
        ('Propietario', 'Existencias', 'SYSTEM_BOOTSTRAP'),
        ('Propietario', 'Embarques y Coleccion', 'SYSTEM_BOOTSTRAP'),
        ('Propietario', 'Cumplimiento de Pedidos', 'SYSTEM_BOOTSTRAP'),
        ('Propietario', 'CRM', 'SYSTEM_BOOTSTRAP'),
        ('Propietario', 'Traslados', 'SYSTEM_BOOTSTRAP'),
        ('Propietario', 'Auditoria', 'SYSTEM_BOOTSTRAP'),
        ('Propietario', 'Presupuesto', 'SYSTEM_BOOTSTRAP'),
        ('Propietario', 'Reportes', 'SYSTEM_BOOTSTRAP'),
        ('Propietario', 'Mar-IA Agent', 'SYSTEM_BOOTSTRAP');
    PRINT 'Permisos iniciales para "Propietario" sembrados.';
END;
GO

-- Sembrado inicial de permisos para SuperAdministrador (Acceso Completo a toda la App)
IF NOT EXISTS (SELECT 1 FROM dbo.WallyPermisoRol WHERE Rol = 'SuperAdministrador')
BEGIN
    INSERT INTO dbo.WallyPermisoRol (Rol, Pagina, ActualizadoPor)
    VALUES 
        ('SuperAdministrador', 'Resumen Ventas', 'SYSTEM_BOOTSTRAP'),
        ('SuperAdministrador', 'Asesores', 'SYSTEM_BOOTSTRAP'),
        ('SuperAdministrador', 'Gerencia Asesores', 'SYSTEM_BOOTSTRAP'),
        ('SuperAdministrador', 'Gerencia Financiera', 'SYSTEM_BOOTSTRAP'),
        ('SuperAdministrador', 'Gerencia Producto', 'SYSTEM_BOOTSTRAP'),
        ('SuperAdministrador', 'Diagnostico 360° Tienda', 'SYSTEM_BOOTSTRAP'),
        ('SuperAdministrador', 'Rotacion Derivada', 'SYSTEM_BOOTSTRAP'),
        ('SuperAdministrador', 'Existencias', 'SYSTEM_BOOTSTRAP'),
        ('SuperAdministrador', 'Embarques y Coleccion', 'SYSTEM_BOOTSTRAP'),
        ('SuperAdministrador', 'Cumplimiento de Pedidos', 'SYSTEM_BOOTSTRAP'),
        ('SuperAdministrador', 'CRM', 'SYSTEM_BOOTSTRAP'),
        ('SuperAdministrador', 'Traslados', 'SYSTEM_BOOTSTRAP'),
        ('SuperAdministrador', 'Auditoria', 'SYSTEM_BOOTSTRAP'),
        ('SuperAdministrador', 'Presupuesto', 'SYSTEM_BOOTSTRAP'),
        ('SuperAdministrador', 'Reportes', 'SYSTEM_BOOTSTRAP'),
        ('SuperAdministrador', 'Mar-IA Agent', 'SYSTEM_BOOTSTRAP'),
        ('SuperAdministrador', 'Entrenamiento', 'SYSTEM_BOOTSTRAP'),
        ('SuperAdministrador', 'Configuracion', 'SYSTEM_BOOTSTRAP');
    PRINT 'Permisos iniciales para "SuperAdministrador" sembrados.';
END;
GO

-- Garantizar permiso de Tráfico Cámaras para roles autorizados
IF NOT EXISTS (SELECT 1 FROM dbo.WallyPermisoRol WHERE Rol = 'Encargado Tienda' AND Pagina = N'Tráfico Cámaras')
    INSERT INTO dbo.WallyPermisoRol (Rol, Pagina, ActualizadoPor) VALUES ('Encargado Tienda', N'Tráfico Cámaras', 'SYSTEM_BOOTSTRAP');
IF NOT EXISTS (SELECT 1 FROM dbo.WallyPermisoRol WHERE Rol = 'Propietario' AND Pagina = N'Tráfico Cámaras')
    INSERT INTO dbo.WallyPermisoRol (Rol, Pagina, ActualizadoPor) VALUES ('Propietario', N'Tráfico Cámaras', 'SYSTEM_BOOTSTRAP');
IF NOT EXISTS (SELECT 1 FROM dbo.WallyPermisoRol WHERE Rol = 'SuperAdministrador' AND Pagina = N'Tráfico Cámaras')
    INSERT INTO dbo.WallyPermisoRol (Rol, Pagina, ActualizadoPor) VALUES ('SuperAdministrador', N'Tráfico Cámaras', 'SYSTEM_BOOTSTRAP');
GO
