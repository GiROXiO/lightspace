// Lista las notificaciones paginadas del usuario con total, no_leidas y la estructura de vista_notificaciones_pendientes.

MATCH (u:Usuario {id: $uid})
OPTIONAL MATCH (u)-[:RECIBIO]->(todas:Notificacion)
WITH u,
     count(todas) AS total,
     count(CASE WHEN todas.leida = false THEN 1 END) AS no_leidas
CALL {
  WITH u
  MATCH (u)-[:RECIBIO]->(n:Notificacion)
  OPTIONAL MATCH (n)-[:ORIGEN]->(o:Usuario)
  OPTIONAL MATCH (n)-[:SOBRE]->(p:Publicacion)
  WITH n, o, p
  ORDER BY n.fecha DESC, n.id
  SKIP ($pagina - 1) * $tamano
  LIMIT $tamano
  RETURN collect(n {
    .id, .tipo, .mensaje, .leida, .fecha,
    origen: o {.id, .nombre, .apellido, .foto_url},
    publicacion_id: p.id
  }) AS notificaciones
}
RETURN total,
       no_leidas,
       notificaciones;