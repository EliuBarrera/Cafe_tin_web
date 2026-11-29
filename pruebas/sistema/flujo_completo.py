#!/usr/bin/env python3
"""Prueba de sistema de punta a punta contra una API desplegada (perfil prod, pasarela simulada).

Recorre los flujos del negocio con los tres roles y los errores esperados, e imprime una tabla con el
resultado esperado y el obtenido de cada caso. Termina con código 1 si algún caso falla.

Requisitos: la API con un cafetín, su dueño y los datos de api/scripts/datos_demo.py. Modifica datos
(crea un pedido, desactiva al trabajador demo 2): úsala en un entorno de prueba, nunca en producción.

    CLAVE_DUENO=... CLAVE_DEMO=... python3 pruebas/sistema/flujo_completo.py http://localhost:8080 --dueno <correo>
"""

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "api" / "scripts"))
from datos_demo import Api, iniciar_sesion  # noqa: E402

resultados = []


def caso(codigo, descripcion, esperado, obtenido, ok):
    resultados.append((codigo, descripcion, esperado, str(obtenido), "Aprobado" if ok else "Fallido"))


def main():
    p = argparse.ArgumentParser()
    p.add_argument("base_url")
    p.add_argument("--dueno", required=True)
    args = p.parse_args()
    api = Api(args.base_url)
    clave_dueno, clave_demo = os.environ["CLAVE_DUENO"], os.environ["CLAVE_DEMO"]

    # ---- Cuentas y seguridad
    td, rol, id_caf = iniciar_sesion(api, args.dueno, clave_dueno)
    caso("S-01", "Login del dueño", "200, rol DUENO", rol, rol == "DUENO")
    e, d = api.llamar("POST", "/api/auth/login", {"correo": args.dueno, "contrasena": "no-es-la-clave"})
    caso("S-02", "Login con contraseña errónea", "401 NO_AUTENTICADO", f"{e} {d.get('codigo')}", e == 401 and d.get("codigo") == "NO_AUTENTICADO")
    e, d = api.llamar("POST", "/api/auth/registro", {"nombre": "Ana", "apellidos": "Torres Vega", "correo": "estudiante.demo1@ucvvirtual.edu.pe",
                                                     "contrasena": "Clave-2026x", "codigo": "DEMO999999", "carrera": "Sistemas", "ciclo": 6})
    caso("S-03", "Registro con correo ya usado", "409", e, e == 409)
    e, _ = api.llamar("GET", "/api/catalogo")
    caso("S-04", "Catálogo sin token", "401", e, e == 401)
    te, _, _ = iniciar_sesion(api, "estudiante.demo1@ucvvirtual.edu.pe", clave_demo)
    te2, _, _ = iniciar_sesion(api, "estudiante.demo2@ucvvirtual.edu.pe", clave_demo)
    tt, _, _ = iniciar_sesion(api, "trabajador.demo1@cafetin.pe", clave_demo)
    e, _ = api.llamar("GET", "/api/reportes/ingresos", token=tt)
    caso("S-05", "Trabajador entra a reportes", "403", e, e == 403)
    e, _ = api.llamar("GET", "/api/despacho/pedidos", token=te)
    caso("S-06", "Estudiante entra a despacho", "403", e, e == 403)

    # ---- Catálogo y pedido (RF-04, RF-05)
    e, cafs = api.llamar("GET", "/api/cafeterias", token=te)
    caso("S-07", "Estudiante ve los cafetines", "200, al menos 1", f"{e}, {len(cafs or [])}", e == 200 and len(cafs) >= 1)
    e, _ = api.llamar("GET", "/api/catalogo", token=te)
    caso("S-08", "Catálogo sin elegir cafetín", "400", e, e == 400)
    e, cat = api.llamar("GET", f"/api/catalogo?cafeteria={id_caf}", token=te)
    estados = {x["nombre"]: x["estadoStock"] for x in cat}
    caso("S-09", "Catálogo del cafetín con estado de stock", "200, Gelatina AGOTADO", f"{e}, Gelatina {estados.get('Gelatina')}",
         e == 200 and estados.get("Gelatina") == "AGOTADO")
    galletas = next(x for x in cat if x["nombre"] == "Galletas de avena")
    e, d = api.llamar("POST", "/api/pedidos", {"idCafeteria": id_caf, "horaRecojo": "12:30",
                                               "items": [{"idProducto": galletas["idProducto"], "cantidad": 20}]}, te)
    caso("S-10", "Pedido con más unidades que el stock", "409", e, e == 409)
    e, ped = api.llamar("POST", "/api/pedidos", {"idCafeteria": id_caf, "horaRecojo": "12:30",
                                                 "items": [{"idProducto": galletas["idProducto"], "cantidad": 2}]}, te)
    total = float(ped.get("total", 0)) if e == 201 else None
    caso("S-11", "Pedido de 2 galletas (S/ 1,50 c/u)", "201, total 3.00", f"{e}, total {total}", e == 201 and total == 3.0)
    id_ped = ped["id"]

    # ---- Pago (RF-06, RF-07, RF-16)
    e, d = api.llamar("POST", f"/api/pedidos/{id_ped}/pago", {"metodoPago": "EFECTIVO"}, te)
    caso("S-12", "Pagar en efectivo", "400", e, e == 400)
    e, pag = api.llamar("POST", f"/api/pedidos/{id_ped}/pago", {"metodoPago": "YAPE"}, te)
    codigo = (pag.get("recibo") or {}).get("codigoVerificacion", "") if e == 200 else ""
    caso("S-13", "Pagar con Yape", "200, recibo DR-…", f"{e}, {codigo[:3]}…", e == 200 and codigo.startswith("DR-"))
    e, _ = api.llamar("POST", f"/api/pedidos/{id_ped}/pago", {"metodoPago": "YAPE"}, te)
    caso("S-14", "Pagar el mismo pedido dos veces", "409", e, e == 409)
    e, _ = api.llamar("GET", f"/api/pedidos/{id_ped}", token=te2)
    caso("S-15", "Otro estudiante consulta el pedido", "404", e, e == 404)
    _, prods = api.llamar("GET", "/api/productos", token=td)
    stock = next(x for x in prods if x["nombre"] == "Galletas de avena")["cantidadDisponible"]
    caso("S-16", "El pago descuenta el stock (11 → 9)", "9", stock, stock == 9)
    _, alertas = api.llamar("GET", "/api/alertas", token=td)
    alerta = [a for a in alertas if a["producto"] == "Galletas de avena"]
    caso("S-17", "Cruzar el mínimo genera la alerta", "1 alerta STOCK_BAJO", f"{len(alerta)} {alerta[0]['tipo'] if alerta else ''}",
         len(alerta) == 1 and alerta[0]["tipo"] == "STOCK_BAJO")

    # ---- Despacho (RF-10 a RF-14)
    _, en_curso = api.llamar("GET", "/api/despacho/pedidos", token=tt)
    fila = next((x for x in en_curso if x["idPedido"] == id_ped), None)
    caso("S-18", "El pedido pagado aparece en despacho sin el código", "presente, sin codigoVerificacion",
         "presente" if fila else "ausente", fila is not None and "codigoVerificacion" not in fila)
    r = f"/api/despacho/pedidos/{id_ped}"
    estados_ok = []
    for paso in ["confirmar", "preparar", "listo"]:
        e, d = api.llamar("POST", f"{r}/{paso}", token=tt)
        estados_ok.append(d.get("estado") if e == 200 else str(e))
    caso("S-19", "Confirmar, preparar y marcar listo", "CONFIRMADO, EN_PREPARACION, LISTO", ", ".join(estados_ok),
         estados_ok == ["CONFIRMADO", "EN_PREPARACION", "LISTO"])
    e, _ = api.llamar("POST", f"{r}/confirmar", token=tt)
    caso("S-20", "Transición inválida (LISTO → CONFIRMADO)", "409", e, e == 409)
    e, _ = api.llamar("POST", f"{r}/entregar", token=tt)
    caso("S-21", "Entregar sin verificar el recibo", "409", e, e == 409)
    e, _ = api.llamar("POST", f"{r}/verificar", {"codigoVerificacion": "DR-1-0000"}, tt)
    caso("S-22", "Verificar con un código equivocado", "409", e, e == 409)
    e1, _ = api.llamar("POST", f"{r}/verificar", {"codigoVerificacion": codigo}, tt)
    e2, d = api.llamar("POST", f"{r}/entregar", token=tt)
    caso("S-23", "Verificar el código correcto y entregar", "200, ENTREGADO", f"{e1}/{e2}, {d.get('estado')}", e1 == 200 and d.get("estado") == "ENTREGADO")
    _, avisos = api.llamar("GET", "/api/usuarios/me/notificaciones", token=te)
    tipos = {a["tipo"] for a in avisos if a.get("idPedido") == id_ped}
    caso("S-24", "El estudiante recibió los avisos del pedido", "CONFIRMADO, LISTO, ENTREGADO", ", ".join(sorted(tipos)),
         {"PEDIDO_CONFIRMADO", "PEDIDO_LISTO", "PEDIDO_ENTREGADO"} <= tipos)

    # ---- Inventario e ingresos (RF-18, RF-20, RF-21)
    e, d = api.llamar("PATCH", f"/api/inventario/{galletas['idProducto']}/recarga", {"cantidad": 24}, td)
    _, alertas = api.llamar("GET", "/api/alertas", token=td)
    pendientes = [a for a in alertas if a["producto"] == "Galletas de avena"]
    caso("S-25", "Recargar stock atiende la alerta", "200, 0 alertas pendientes", f"{e}, {len(pendientes)}", e == 200 and not pendientes)
    e, ing = api.llamar("GET", "/api/reportes/ingresos", token=td)
    pagados = sum(x.get("pedidosPagados", 0) for x in ing) if e == 200 else 0
    caso("S-26", "Ingresos del día incluyen las ventas", "200, al menos 1 pedido pagado", f"{e}, {pagados}", e == 200 and pagados >= 1)

    # ---- Trabajador desactivado (RF-02)
    _, trabs = api.llamar("GET", "/api/trabajadores", token=td)
    t2 = next(x for x in trabs if x["correo"] == "trabajador.demo2@cafetin.pe")
    tt2, _, _ = iniciar_sesion(api, "trabajador.demo2@cafetin.pe", clave_demo)
    api.llamar("PATCH", f"/api/trabajadores/{t2['id']}/estado", {"activo": False}, td)
    e, d = api.llamar("GET", "/api/despacho/pedidos", token=tt2)
    caso("S-27", "Trabajador desactivado con sesión abierta", "401", e, e == 401)
    api.llamar("PATCH", f"/api/trabajadores/{t2['id']}/estado", {"activo": True}, td)

    ancho = max(len(r[1]) for r in resultados)
    for c, desc, esp, obt, est in resultados:
        print(f"{c}  {desc:<{ancho}}  esperado: {esp:<34} obtenido: {obt:<34} {est}")
    fallidos = sum(r[4] == "Fallido" for r in resultados)
    print(f"\n{len(resultados)} casos, {len(resultados) - fallidos} aprobados, {fallidos} fallidos")
    sys.exit(1 if fallidos else 0)


if __name__ == "__main__":
    main()
