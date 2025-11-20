import os
from datetime import datetime
from flask import Flask, render_template, request, redirect, url_for, flash
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import func
import pandas as pd

app = Flask(__name__)

# SECRET KEY (ajuste se quiser)
app.secret_key = os.getenv("SECRET_KEY", "metrifymetrix-secret")

# DATABASE URL (Postgres ou SQLite)
db_url = os.getenv("DATABASE_URL", "sqlite:///metrifiy.db")
if db_url.startswith("postgres://"):
    db_url = db_url.replace("postgres://", "postgresql://", 1)

app.config["SQLALCHEMY_DATABASE_URI"] = db_url
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

db = SQLAlchemy(app)


# -------------------- MODELOS --------------------

class Configuracao(db.Model):
    __tablename__ = "configuracoes"
    id = db.Column(db.Integer, primary_key=True)
    imposto_percent = db.Column(db.Float, default=0.0)
    despesas_percent = db.Column(db.Float, default=0.0)
    estoque_min_padrao = db.Column(db.Integer, default=0)


class Produto(db.Model):
    __tablename__ = "produtos"
    id = db.Column(db.Integer, primary_key=True)
    nome = db.Column(db.String(255), nullable=False)
    sku = db.Column(db.String(100))
    custo = db.Column(db.Float, default=0.0)
    preco = db.Column(db.Float, default=0.0)
    estoque = db.Column(db.Integer, default=0)
    estoque_min = db.Column(db.Integer, default=0)


class Importacao(db.Model):
    __tablename__ = "importacoes"
    id = db.Column(db.Integer, primary_key=True)
    data = db.Column(db.DateTime, default=datetime.utcnow)
    total_vendas = db.Column(db.Integer, default=0)
    status = db.Column(db.String(50), default="OK")


class Venda(db.Model):
    __tablename__ = "vendas"
    id = db.Column(db.Integer, primary_key=True)
    data = db.Column(db.DateTime, default=datetime.utcnow)
    produto_id = db.Column(db.Integer, db.ForeignKey("produtos.id"), nullable=False)
    quantidade = db.Column(db.Integer, default=1)

    receita_bruta = db.Column(db.Float, default=0.0)
    comissao = db.Column(db.Float, default=0.0)
    imposto = db.Column(db.Float, default=0.0)
    despesas = db.Column(db.Float, default=0.0)
    custo_total = db.Column(db.Float, default=0.0)
    receita_liquida = db.Column(db.Float, default=0.0)
    lucro_liquido = db.Column(db.Float, default=0.0)

    importacao_id = db.Column(db.Integer, db.ForeignKey("importacoes.id"))

    produto = db.relationship("Produto", backref="vendas")
    importacao = db.relationship("Importacao", backref="vendas")


def get_cfg():
    cfg = Configuracao.query.get(1)
    if not cfg:
        cfg = Configuracao(id=1, imposto_percent=0.0, despesas_percent=0.0, estoque_min_padrao=0)
        db.session.add(cfg)
        db.session.commit()
    return cfg


# -------------------- DASHBOARD --------------------

@app.route("/")
def dashboard():
    total_produtos = Produto.query.count()
    estoque_total = db.session.query(func.coalesce(func.sum(Produto.estoque), 0)).scalar() or 0

    receita_total = db.session.query(func.coalesce(func.sum(Venda.receita_bruta), 0)).scalar() or 0
    lucro_total = db.session.query(func.coalesce(func.sum(Venda.lucro_liquido), 0)).scalar() or 0
    comissao_total = db.session.query(func.coalesce(func.sum(Venda.comissao), 0)).scalar() or 0

    qtd_vendas = Venda.query.count()
    ticket_medio = receita_total / qtd_vendas if qtd_vendas else 0

    receita_base_margem = db.session.query(func.coalesce(func.sum(Venda.receita_bruta), 0)).scalar() or 0
    margem_media = (lucro_total / receita_base_margem * 100) if receita_base_margem > 0 else 0

    # Produto mais vendido (por quantidade)
    sub_qtd = db.session.query(
        Venda.produto_id,
        func.sum(Venda.quantidade).label("qtd")
    ).group_by(Venda.produto_id).subquery()

    produto_mais_vendido = None
    row = db.session.query(Produto.nome, sub_qtd.c.qtd) \
        .join(sub_qtd, Produto.id == sub_qtd.c.produto_id) \
        .order_by(sub_qtd.c.qtd.desc()).first()
    if row:
        produto_mais_vendido = (row[0], row[1])

    # Produto com maior lucro total
    sub_lucro = db.session.query(
        Venda.produto_id,
        func.sum(Venda.lucro_liquido).label("lucro")
    ).group_by(Venda.produto_id).subquery()

    produto_maior_lucro = None
    row = db.session.query(Produto.nome, sub_lucro.c.lucro) \
        .join(sub_lucro, Produto.id == sub_lucro.c.produto_id) \
        .order_by(sub_lucro.c.lucro.desc()).first()
    if row:
        produto_maior_lucro = (row[0], row[1])

    # Pior margem (produto com menor margem % dentre os que vendem)
    sub_receita = db.session.query(
        Venda.produto_id,
        func.sum(Venda.receita_bruta).label("receita"),
        func.sum(Venda.lucro_liquido).label("lucro")
    ).group_by(Venda.produto_id).subquery()

    produto_pior_margem = None
    rows = db.session.query(Produto.nome, sub_receita.c.receita, sub_receita.c.lucro) \
        .join(sub_receita, Produto.id == sub_receita.c.produto_id).all()
    menor_margem = None
    for nome, receita, lucro in rows:
        if receita and receita > 0:
            margem = (lucro / receita) * 100
            if menor_margem is None or margem < menor_margem[1]:
                menor_margem = (nome, margem)
    if menor_margem:
        produto_pior_margem = (menor_margem[0], menor_margem[1])

    cfg = get_cfg()

    return render_template(
        "dashboard.html",
        total_produtos=total_produtos,
        estoque_total=estoque_total,
        receita_total=receita_total,
        lucro_total=lucro_total,
        margem_media=margem_media,
        ticket_medio=ticket_medio,
        comissao_total=comissao_total,
        produto_mais_vendido=produto_mais_vendido,
        produto_maior_lucro=produto_maior_lucro,
        produto_pior_margem=produto_pior_margem,
        cfg=cfg,
    )


# -------------------- PRODUTOS --------------------

@app.route("/produtos")
def lista_produtos():
    produtos = Produto.query.order_by(Produto.nome).all()
    return render_template("produtos.html", produtos=produtos)


@app.route("/produtos/novo", methods=["GET", "POST"])
def novo_produto():
    if request.method == "POST":
        nome = request.form["nome"]
        sku = request.form.get("sku")
        custo = float(request.form.get("custo", 0) or 0)
        preco = float(request.form.get("preco", 0) or 0)
        estoque = int(request.form.get("estoque", 0) or 0)

        cfg = get_cfg()
        produto = Produto(
            nome=nome,
            sku=sku,
            custo=custo,
            preco=preco,
            estoque=estoque,
            estoque_min=cfg.estoque_min_padrao,
        )
        db.session.add(produto)
        db.session.commit()
        flash("Produto cadastrado com sucesso!", "success")
        return redirect(url_for("lista_produtos"))

    return render_template("produto_form.html", titulo="Novo Produto", produto=None)


@app.route("/produtos/<int:id>/editar", methods=["GET", "POST"])
def editar_produto(id):
    produto = Produto.query.get_or_404(id)
    if request.method == "POST":
        produto.nome = request.form["nome"]
        produto.sku = request.form.get("sku")
        produto.custo = float(request.form.get("custo", 0) or 0)
        produto.preco = float(request.form.get("preco", 0) or 0)
        produto.estoque = int(request.form.get("estoque", 0) or 0)
        db.session.commit()
        flash("Produto atualizado com sucesso!", "success")
        return redirect(url_for("lista_produtos"))
    return render_template("produto_form.html", titulo="Editar Produto", produto=produto)


@app.route("/produtos/<int:id>/excluir")
def excluir_produto(id):
    produto = Produto.query.get_or_404(id)
    if produto.vendas:
        flash("Não é possível excluir produto com vendas associadas.", "danger")
        return redirect(url_for("lista_produtos"))
    db.session.delete(produto)
    db.session.commit()
    flash("Produto excluído com sucesso!", "success")
    return redirect(url_for("lista_produtos"))


# -------------------- ESTOQUE --------------------

@app.route("/estoque")
def estoque_view():
    produtos = Produto.query.order_by(Produto.nome).all()
    return render_template("estoque.html", produtos=produtos)


@app.route("/estoque/<int:id>/movimentar", methods=["GET", "POST"])
def movimentar_estoque(id):
    produto = Produto.query.get_or_404(id)
    if request.method == "POST":
        tipo = request.form["tipo"]
        qtd = int(request.form.get("quantidade", 0) or 0)
        if qtd <= 0:
            flash("Quantidade deve ser maior que zero.", "danger")
            return redirect(url_for("movimentar_estoque", id=id))

        if tipo == "entrada":
            produto.estoque += qtd
        elif tipo == "saida":
            if produto.estoque < qtd:
                flash("Estoque insuficiente.", "danger")
                return redirect(url_for("movimentar_estoque", id=id))
            produto.estoque -= qtd

        db.session.commit()
        flash("Movimentação registrada.", "success")
        return redirect(url_for("estoque_view"))

    return render_template("estoque_movimentacao.html", produto=produto)


# -------------------- IMPORTAÇÃO VENDAS ML --------------------

@app.route("/importar", methods=["GET", "POST"])
def importar_ml_view():
    if request.method == "POST":
        if "arquivo" not in request.files:
            flash("Nenhum arquivo enviado.", "danger")
            return redirect(url_for("importar_ml_view"))

        file = request.files["arquivo"]
        if file.filename == "":
            flash("Arquivo inválido.", "danger")
            return redirect(url_for("importar_ml_view"))

        try:
            if file.filename.lower().endswith(".xlsx") or file.filename.lower().endswith(".xls"):
                df = pd.read_excel(file)
            else:
                df = pd.read_csv(file, sep=";")

            df_cols = {c.lower(): c for c in df.columns}

            # Tentativa de mapeamento de colunas típicas
            col_nome = df_cols.get("titulo") or df_cols.get("produto") or df_cols.get("nome do anúncio")
            col_qtd = df_cols.get("quantidade") or df_cols.get("qtd")
            col_receita = df_cols.get("receita") or df_cols.get("receita bruta") or df_cols.get("valor bruto")
            col_comissao = df_cols.get("comissão") or df_cols.get("comissao")
            col_valor_liq = df_cols.get("valor líquido") or df_cols.get("valor liquido") or df_cols.get("receita líquida")

            if not col_nome or not col_qtd or not col_receita:
                flash("Não foi possível identificar as colunas obrigatórias (produto, quantidade, receita).", "danger")
                return redirect(url_for("importar_ml_view"))

            cfg = get_cfg()
            imp = Importacao(data=datetime.utcnow(), total_vendas=0, status="OK")
            db.session.add(imp)
            db.session.flush()  # para ter imp.id

            total_vendas = 0

            for _, row in df.iterrows():
                nome_prod = str(row[col_nome]).strip()
                try:
                    qtd = int(row[col_qtd])
                except Exception:
                    continue

                receita_bruta = float(row[col_receita]) if not pd.isna(row[col_receita]) else 0.0
                comissao = float(row[col_comissao]) if col_comissao and not pd.isna(row[col_comissao]) else 0.0
                valor_liq_base = float(row[col_valor_liq]) if col_valor_liq and not pd.isna(row[col_valor_liq]) else (receita_bruta - comissao)

                produto = Produto.query.filter(func.lower(Produto.nome) == nome_prod.lower()).first()
                if not produto:
                    # Se o produto não existe, pula (ou poderia criar automático)
                    continue

                imposto = receita_bruta * (cfg.imposto_percent / 100.0)
                despesas = valor_liq_base * (cfg.despesas_percent / 100.0)
                custo_total = (produto.custo or 0.0) * qtd

                receita_liquida = receita_bruta - comissao - imposto - despesas
                lucro_liquido = receita_liquida - custo_total

                venda = Venda(
                    data=datetime.utcnow(),
                    produto_id=produto.id,
                    quantidade=qtd,
                    receita_bruta=receita_bruta,
                    comissao=comissao,
                    imposto=imposto,
                    despesas=despesas,
                    custo_total=custo_total,
                    receita_liquida=receita_liquida,
                    lucro_liquido=lucro_liquido,
                    importacao_id=imp.id,
                )
                db.session.add(venda)

                # Baixa de estoque
                produto.estoque = (produto.estoque or 0) - qtd
                total_vendas += 1

            imp.total_vendas = total_vendas
            db.session.commit()
            flash(f"Importação concluída. Vendas inseridas: {total_vendas}", "success")
        except Exception as e:
            db.session.rollback()
            flash(f"Erro ao importar arquivo: {e}", "danger")

        return redirect(url_for("importar_ml_view"))

    importacoes = Importacao.query.order_by(Importacao.data.desc()).all()
    return render_template("importar.html", importacoes=importacoes)


@app.route("/importacoes/<int:id>/excluir")
def excluir_importacao(id):
    imp = Importacao.query.get_or_404(id)
    # Devolve estoque e apaga vendas dessa importação
    for v in list(imp.vendas):
        produto = v.produto
        if produto:
            produto.estoque = (produto.estoque or 0) + (v.quantidade or 0)
        db.session.delete(v)
    db.session.delete(imp)
    db.session.commit()
    flash("Importação e vendas associadas excluídas.", "success")
    return redirect(url_for("importar_ml_view"))


# -------------------- VENDAS --------------------

@app.route("/vendas")
def lista_vendas():
    data_ini = request.args.get("data_ini")
    data_fim = request.args.get("data_fim")

    query = Venda.query.join(Produto)
    if data_ini:
        dt_ini = datetime.strptime(data_ini, "%Y-%m-%d")
        query = query.filter(Venda.data >= dt_ini)
    if data_fim:
        dt_fim = datetime.strptime(data_fim, "%Y-%m-%d")
        dt_fim = dt_fim.replace(hour=23, minute=59, second=59)
        query = query.filter(Venda.data <= dt_fim)

    vendas = query.order_by(Venda.data.desc()).all()
    return render_template("lista_vendas.html", vendas=vendas)


@app.route("/vendas/<int:id>/excluir")
def excluir_venda(id):
    venda = Venda.query.get_or_404(id)
    produto = venda.produto
    if produto:
        produto.estoque = (produto.estoque or 0) + (venda.quantidade or 0)
    db.session.delete(venda)
    db.session.commit()
    flash("Venda excluída e estoque ajustado.", "success")
    return redirect(url_for("lista_vendas"))


# -------------------- RELATÓRIO DE VENDAS --------------------

@app.route("/relatorio_vendas")
def relatorio_vendas():
    ini = request.args.get("ini")
    fim = request.args.get("fim")

    query = Venda.query.join(Produto)
    if ini:
        dt_ini = datetime.strptime(ini, "%Y-%m-%d")
        query = query.filter(Venda.data >= dt_ini)
    if fim:
        dt_fim = datetime.strptime(fim, "%Y-%m-%d")
        dt_fim = dt_fim.replace(hour=23, minute=59, second=59)
        query = query.filter(Venda.data <= dt_fim)

    vendas = query.all()

    # Agrega por produto
    rel = {}
    for v in vendas:
        nome = v.produto.nome if v.produto else "SEM PRODUTO"
        if nome not in rel:
            rel[nome] = {
                "produto": nome,
                "quantidade": 0,
                "receita_bruta": 0.0,
                "comissao_total": 0.0,
                "receita_liquida": 0.0,
                "custo_total": 0.0,
                "lucro_total": 0.0,
            }
        rel[nome]["quantidade"] += v.quantidade or 0
        rel[nome]["receita_bruta"] += v.receita_bruta or 0.0
        rel[nome]["comissao_total"] += v.comissao or 0.0
        rel[nome]["receita_liquida"] += v.receita_liquida or 0.0
        rel[nome]["custo_total"] += v.custo_total or 0.0
        rel[nome]["lucro_total"] += v.lucro_liquido or 0.0

    relatorio = list(rel.values())

    # Totais
    totais = {
        "qtd": sum(r["quantidade"] for r in relatorio),
        "receita": sum(r["receita_bruta"] for r in relatorio),
        "comissao": sum(r["comissao_total"] for r in relatorio),
        "receita_liq": sum(r["receita_liquida"] for r in relatorio),
        "custo": sum(r["custo_total"] for r in relatorio),
        "lucro": sum(r["lucro_total"] for r in relatorio),
    }

    class Obj:  # helper simples para acesso como atributo no template
        def __init__(self, d):
            self.__dict__.update(d)

    relatorio_obj = [Obj(r) for r in relatorio]
    totais_obj = Obj(totais)

    return render_template("relatorio_vendas.html", relatorio=relatorio_obj, totais=totais_obj)


# -------------------- RELATÓRIO DE LUCRO --------------------

@app.route("/relatorio_lucro")
def relatorio_lucro():
    ini = request.args.get("ini")
    fim = request.args.get("fim")

    query = Venda.query.join(Produto)
    if ini:
        dt_ini = datetime.strptime(ini, "%Y-%m-%d")
        query = query.filter(Venda.data >= dt_ini)
    if fim:
        dt_fim = datetime.strptime(fim, "%Y-%m-%d")
        dt_fim = dt_fim.replace(hour=23, minute=59, second=59)
        query = query.filter(Venda.data <= dt_fim)

    vendas = query.all()

    # Agrega por produto
    rel = {}
    for v in vendas:
        nome = v.produto.nome if v.produto else "SEM PRODUTO"
        if nome not in rel:
            rel[nome] = {
                "produto": nome,
                "receita_bruta": 0.0,
                "comissao": 0.0,
                "imposto": 0.0,
                "despesas": 0.0,
                "custo": 0.0,
                "receita_liquida": 0.0,
                "lucro_liquido": 0.0,
            }
        rel[nome]["receita_bruta"] += v.receita_bruta or 0.0
        rel[nome]["comissao"] += v.comissao or 0.0
        rel[nome]["imposto"] += v.imposto or 0.0
        rel[nome]["despesas"] += v.despesas or 0.0
        rel[nome]["custo"] += v.custo_total or 0.0
        rel[nome]["receita_liquida"] += v.receita_liquida or 0.0
        rel[nome]["lucro_liquido"] += v.lucro_liquido or 0.0

    relatorio = []
    for nome, d in rel.items():
        receita = d["receita_bruta"]
        lucro = d["lucro_liquido"]
        margem_liquida = (lucro / receita * 100) if receita > 0 else 0.0
        d["margem_liquida"] = margem_liquida
        relatorio.append(d)

    totais = {
        "receita_bruta": sum(r["receita_bruta"] for r in relatorio),
        "comissao": sum(r["comissao"] for r in relatorio),
        "imposto": sum(r["imposto"] for r in relatorio),
        "despesas": sum(r["despesas"] for r in relatorio),
        "custo": sum(r["custo"] for r in relatorio),
        "receita_liquida": sum(r["receita_liquida"] for r in relatorio),
        "lucro_liquido": sum(r["lucro_liquido"] for r in relatorio),
    }
    receita_total = totais["receita_bruta"]
    lucro_total = totais["lucro_liquido"]
    totais["margem_liquida"] = (lucro_total / receita_total * 100) if receita_total > 0 else 0.0

    class Obj:
        def __init__(self, d):
            self.__dict__.update(d)

    relatorio_obj = [Obj(r) for r in relatorio]
    totais_obj = Obj(totais)

    return render_template("relatorio_lucro.html", relatorio=relatorio_obj, totais=totais_obj)


# -------------------- CONFIGURAÇÕES --------------------

@app.route("/configuracoes", methods=["GET", "POST"])
def configuracoes_view():
    cfg = get_cfg()
    if request.method == "POST":
        cfg.imposto_percent = float(request.form.get("imposto", 0) or 0)
        cfg.despesas_percent = float(request.form.get("despesas", 0) or 0)
        cfg.estoque_min_padrao = int(request.form.get("estoque_min", 0) or 0)
        db.session.commit()
        flash("Configurações salvas com sucesso!", "success")
        return redirect(url_for("configuracoes_view"))
    return render_template("configuracoes.html", cfg=cfg)


# -------------------- MAIN --------------------

if __name__ == "__main__":
    with app.app_context():
        db.create_all()
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", 5000)), debug=True)
