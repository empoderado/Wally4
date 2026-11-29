/*
    WallyAgent 4.0
    Script 16 - Crear vista VwRef_Precio en WallyBD.

    Objetivo:
    - Proveer una vista publica y ligera en WallyBD con la Referencia y su Precio
      original de lista.
    - Facilita consultas rapidas de precio por referencia sin tener que recorrer
      el historico de ventas.
*/

USE WallyBD;
GO

CREATE OR ALTER VIEW dbo.VwRef_Precio
AS
SELECT 
    UPPER(TRIM(t1.Descripcion)) AS Referencia,
    CAST(MAX(ISNULL(ap.Precio, a.PrecioOriginal)) AS decimal(18, 2)) AS Precio
FROM StudioF.dbo.Articulo a
INNER JOIN StudioF.dbo.Tabla1 t1 ON a.IdTabla1 = t1.IdTabla1
LEFT JOIN StudioF.dbo.ArticuloPrecio ap ON a.idArticulo = ap.idArticulo AND ap.idTipoPrecio = 1
WHERE t1.Descripcion IS NOT NULL AND TRIM(t1.Descripcion) != ''
GROUP BY UPPER(TRIM(t1.Descripcion));
GO
