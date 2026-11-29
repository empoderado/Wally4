/*
    WallyAgent 4.0
    Script 14 - Crear tabla dbo.WallyUsuarioRol y sembrado inicial.
*/

USE WallyBD;
GO

IF OBJECT_ID('dbo.WallyUsuarioRol', 'U') IS NULL
BEGIN
    CREATE TABLE dbo.WallyUsuarioRol (
        WindowsUsername VARCHAR(100) NOT NULL CONSTRAINT PK_WallyUsuarioRol PRIMARY KEY,
        Rol VARCHAR(30) NOT NULL CONSTRAINT CK_WallyUsuarioRol_Rol CHECK (Rol IN ('Encargado Tienda', 'Propietario', 'SuperAdministrador')),
        SucursalAsignada VARCHAR(100) NULL,
        ActualizadoPor VARCHAR(100) NULL,
        FechaActualizacion DATETIME NOT NULL DEFAULT GETDATE()
    );
    PRINT 'Tabla dbo.WallyUsuarioRol creada.';
END
ELSE
BEGIN
    PRINT 'La tabla dbo.WallyUsuarioRol ya existe.';
END;
GO

-- Sembrado inicial para el Administrador del Sistema
-- Se almacena en minúsculas para comparaciones no sensitivas
IF NOT EXISTS (SELECT 1 FROM dbo.WallyUsuarioRol WHERE WindowsUsername = 'administrator')
BEGIN
    INSERT INTO dbo.WallyUsuarioRol (WindowsUsername, Rol, SucursalAsignada, ActualizadoPor)
    VALUES ('administrator', 'SuperAdministrador', NULL, 'SYSTEM_BOOTSTRAP');
    PRINT 'Usuario inicial "administrator" sembrado como SuperAdministrador.';
END;
GO
