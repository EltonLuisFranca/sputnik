// Item do Qt Quick que desenha centenas de milhares de pontos numa chamada só. A forma é montada uma
// vez no processador; o movimento é todo do sombreador, que recebe os vetores p0 a p7.
#include <QQmlExtensionPlugin>
#include <QQuickItem>
#include <QSGGeometryNode>
#include <QSGMaterial>
#include <QVector3D>
#include <QVector4D>
#include <algorithm>
#include <array>
#include <cmath>
#include <cstring>
#include <random>
#include <vector>

namespace {

struct Ponto { float a[4], b[4], c[4]; };   // a: posição e tipo; b: normal e sorteio; c: sorteios
constexpr int VETORES = 8;
constexpr float PI = 3.14159265f;

const QSGGeometry::AttributeSet &atributos()
{
    static const QSGGeometry::Attribute lista[] = {
        QSGGeometry::Attribute::create(0, 4, QSGGeometry::FloatType, true),
        QSGGeometry::Attribute::create(1, 4, QSGGeometry::FloatType),
        QSGGeometry::Attribute::create(2, 4, QSGGeometry::FloatType),
    };
    static const QSGGeometry::AttributeSet conjunto = { 3, sizeof(Ponto), lista };
    return conjunto;
}

// ── a figura ──
// Altura da cabeça = 1, queixo em y = 0. Cada linha é um corte: altura, meia largura, meia
// profundidade e o quanto o centro vai para a frente.
struct Corte { float y, l, p, z; };

const std::vector<Corte> CABECA = {
    { 1.000f, .000f, .000f, -.06f }, { .990f, .080f, .110f, -.06f }, { .960f, .155f, .210f, -.06f },
    { .900f, .232f, .310f, -.055f }, { .810f, .295f, .385f, -.05f }, { .700f, .334f, .430f, -.04f },
    { .580f, .345f, .440f, -.03f }, { .460f, .336f, .425f, -.015f }, { .350f, .316f, .390f, .01f },
    { .240f, .284f, .340f, .05f }, { .150f, .243f, .285f, .09f }, { .080f, .195f, .225f, .13f },
    { .030f, .135f, .155f, .17f }, { .008f, .075f, .085f, .19f }, { .000f, .000f, .000f, .20f },
};
const std::vector<Corte> CORPO = {
    { .200f, .170f, .180f, -.08f }, { .060f, .164f, .172f, -.07f }, { -.080f, .168f, .172f, -.06f },
    { -.170f, .186f, .182f, -.06f }, { -.240f, .240f, .200f, -.06f }, { -.300f, .350f, .215f, -.06f },
    { -.355f, .500f, .228f, -.06f }, { -.410f, .660f, .240f, -.06f }, { -.470f, .800f, .250f, -.06f },
    { -.550f, .905f, .262f, -.05f }, { -.660f, .965f, .278f, -.04f }, { -.820f, .990f, .292f, -.03f },
    { -1.000f, .995f, .300f, -.02f }, { -1.300f, .985f, .300f, -.02f }, { -1.700f, .960f, .295f, -.02f },
    { -2.100f, .940f, .290f, -.02f },
};

float curva(float a, float b, float c, float d, float t)
{
    return .5f * (2 * b + (c - a) * t + (2 * a - 5 * b + 4 * c - d) * t * t + (3 * b - a - 3 * c + d) * t * t * t);
}

Corte cortar(const std::vector<Corte> &v, float t)     // t de 0 a 1, do alto para baixo
{
    const int n = int(v.size());
    const float x = std::clamp(t, 0.f, 1.f) * float(n - 1);
    const int i = std::min(int(x), n - 2);
    const float f = x - float(i);
    const Corte &a = v[std::max(i - 1, 0)], &b = v[i], &c = v[i + 1], &d = v[std::min(i + 2, n - 1)];
    return { curva(a.y, b.y, c.y, d.y, f), std::max(0.f, curva(a.l, b.l, c.l, d.l, f)),
             std::max(0.f, curva(a.p, b.p, c.p, d.p, f)), curva(a.z, b.z, c.z, d.z, f) };
}

float potencia(float v, float e) { return std::copysign(std::pow(std::abs(v), e), v); }

QVector3D naPele(const std::vector<Corte> &v, float t, float angulo, float cheio)
{
    const Corte c = cortar(v, t);
    return { c.l * potencia(std::cos(angulo), cheio), c.y, c.z + c.p * potencia(std::sin(angulo), cheio) };
}

bool dentro(const std::vector<Corte> &v, const QVector3D &p)
{
    if (p.y() > v.front().y || p.y() < v.back().y)
        return false;
    for (size_t i = 0; i + 1 < v.size(); i++) {
        if (p.y() < v[i + 1].y)
            continue;
        const float f = (v[i].y - p.y()) / std::max(1e-4f, v[i].y - v[i + 1].y);
        const float l = std::lerp(v[i].l, v[i + 1].l, f), q = std::lerp(v[i].p, v[i + 1].p, f);
        const float z = std::lerp(v[i].z, v[i + 1].z, f);
        if (l < 1e-3f || q < 1e-3f)
            return false;
        return std::hypot(p.x() / l, (p.z() - z) / q) < .97f;
    }
    return false;
}

using Sorteio = std::mt19937;
float sorte(Sorteio &r) { return std::uniform_real_distribution<float>(0, 1)(r); }

void guardar(std::vector<Ponto> &saida, const QVector3D &p, float tipo, const QVector3D &n, Sorteio &r)
{
    saida.push_back({ { p.x(), p.y(), p.z(), tipo }, { n.x(), n.y(), n.z(), sorte(r) },
                      { sorte(r), sorte(r), sorte(r), sorte(r) } });
}

void forrar(std::vector<Ponto> &saida, const std::vector<Corte> &v, const std::vector<Corte> &outro, float cheio,
            float tipo, int quantos, Sorteio &r)
{
    constexpr float e = .002f;
    auto pele = [&](float t, float g, QVector3D &p, QVector3D &n) {
        p = naPele(v, t, g, cheio);
        const QVector3D dt = naPele(v, std::min(1.f, t + e), g, cheio) - naPele(v, std::max(0.f, t - e), g, cheio);
        const QVector3D dg = naPele(v, t, g + e, cheio) - naPele(v, t, g - e, cheio);
        n = QVector3D::crossProduct(dg, dt);
        const float area = n.length();
        n = area > 0 ? n / area : QVector3D(0, 1, 0);
        const Corte c = cortar(v, t);
        if (QVector3D::dotProduct(n, p - QVector3D(0, c.y, c.z)) < 0)
            n = -n;
        return area;
    };
    // Sorteia por área, para a densidade ser a mesma em toda a pele.
    float maior = 0;
    QVector3D p, n;
    for (int i = 0; i < 8000; i++)
        maior = std::max(maior, pele(sorte(r), sorte(r) * 2 * PI, p, n));
    const size_t alvo = saida.size() + size_t(quantos);
    for (int tentativa = 0; saida.size() < alvo && tentativa < quantos * 60; tentativa++) {
        const float area = pele(sorte(r), sorte(r) * 2 * PI, p, n);
        // As costas nunca aparecem: só a borda, para quando a cabeça vira.
        if (sorte(r) * maior > area || n.z() < -.35f || dentro(outro, p))
            continue;
        guardar(saida, p, tipo, n, r);
    }
}

std::vector<Ponto> figura(int quantos)
{
    Sorteio r(7);
    std::vector<Ponto> v;
    v.reserve(size_t(quantos));
    forrar(v, CABECA, CORPO, 1.f, 0, quantos * 34 / 100, r);
    forrar(v, CORPO, CABECA, .92f, 1, quantos * 57 / 100, r);
    for (int i = 0; i < quantos * 2 / 100; i++) {           // orelhas
        const float lado = i % 2 ? 1.f : -1.f, h = sorte(r) * 2 - 1, g = sorte(r) * 2 * PI;
        const float q = std::sqrt(1 - h * h);
        const QVector3D n(q * std::cos(g), h, q * std::sin(g));
        if (n.x() * lado < -.2f)
            continue;
        guardar(v, { lado * .335f + n.x() * .042f, .47f + n.y() * .105f - n.z() * .01f, -.02f + n.z() * .06f }, 0, n, r);
    }
    while (int(v.size()) < quantos) {                       // poeira em volta
        const float g = sorte(r) * 2 * PI, d = .5f + 1.5f * std::pow(sorte(r), 1.6f);
        guardar(v, { std::cos(g) * d * .95f, .15f + std::sin(g) * d * .8f, sorte(r) - .5f }, 2, { 0, 0, 1 }, r);
    }
    return v;
}

// ── o mar ── a: coluna e linha (0 a 1), 0, tipo (0 água, 1 céu)
std::vector<Ponto> oceano(int quantos)
{
    Sorteio r(11);
    std::vector<Ponto> v;
    v.reserve(size_t(quantos));
    const int ceu = quantos / 60, agua = quantos - ceu;
    const int linhas = std::max(1, int(std::sqrt(agua / 1.6)));
    const int colunas = std::max(1, agua / linhas);
    for (int l = 0; l < linhas; l++)
        for (int c = 0; c < colunas; c++)
            guardar(v, { (c + sorte(r)) / colunas, (l + sorte(r) * .8f) / linhas, 0 }, 0, { 0, 1, 0 }, r);
    for (int i = 0; i < ceu; i++)
        guardar(v, { sorte(r), sorte(r), 0 }, 1, { 0, 1, 0 }, r);
    return v;
}

// ── desenho ──
struct Material : QSGMaterial {
    QString vert, frag;
    std::array<QVector4D, VETORES> p;
    Material() { setFlag(Blending | NoBatching | RequiresFullMatrix); }
    QSGMaterialType *type() const override { static QSGMaterialType mar, gente; return vert.contains(u"oceano") ? &mar : &gente; }
    QSGMaterialShader *createShader(QSGRendererInterface::RenderMode) const override;
    int compare(const QSGMaterial *o) const override { return this == o ? 0 : (this < o ? -1 : 1); }
};

struct Sombreador : QSGMaterialShader {
    Sombreador(const QString &vert, const QString &frag)
    {
        setShaderFileName(VertexStage, vert);
        setShaderFileName(FragmentStage, frag);
        setFlag(UpdatesGraphicsPipelineState);
    }
    bool updateUniformData(RenderState &estado, QSGMaterial *novo, QSGMaterial *) override
    {
        char *d = estado.uniformData()->data();
        const QMatrix4x4 m = estado.combinedMatrix();
        std::memcpy(d, m.constData(), 64);
        const float geral[4] = { estado.opacity(), estado.devicePixelRatio(), 0, 0 };
        std::memcpy(d + 64, geral, 16);
        std::memcpy(d + 80, static_cast<Material *>(novo)->p.data(), VETORES * 16);
        return true;
    }
    bool updateGraphicsPipelineState(RenderState &, GraphicsPipelineState *ps, QSGMaterial *, QSGMaterial *) override
    {
        ps->blendEnable = true;     // luz soma
        ps->srcColor = ps->dstColor = GraphicsPipelineState::One;
        return true;
    }
};

QSGMaterialShader *Material::createShader(QSGRendererInterface::RenderMode) const { return new Sombreador(vert, frag); }

} // namespace

class Pontos : public QQuickItem
{
    Q_OBJECT
    Q_PROPERTY(QString forma MEMBER m_forma NOTIFY mudou)       // "figura" ou "oceano"
    Q_PROPERTY(int quantos MEMBER m_quantos NOTIFY mudou)
    Q_PROPERTY(QUrl vertices MEMBER m_vert NOTIFY mudou)        // sombreadores compilados (.qsb)
    Q_PROPERTY(QUrl fragmentos MEMBER m_frag NOTIFY mudou)
    Q_PROPERTY(QVector4D p0 READ p0 WRITE setP0 NOTIFY mexeu)
    Q_PROPERTY(QVector4D p1 READ p1 WRITE setP1 NOTIFY mexeu)
    Q_PROPERTY(QVector4D p2 READ p2 WRITE setP2 NOTIFY mexeu)
    Q_PROPERTY(QVector4D p3 READ p3 WRITE setP3 NOTIFY mexeu)
    Q_PROPERTY(QVector4D p4 READ p4 WRITE setP4 NOTIFY mexeu)
    Q_PROPERTY(QVector4D p5 READ p5 WRITE setP5 NOTIFY mexeu)
    Q_PROPERTY(QVector4D p6 READ p6 WRITE setP6 NOTIFY mexeu)
    Q_PROPERTY(QVector4D p7 READ p7 WRITE setP7 NOTIFY mexeu)

public:
    Pontos()
    {
        setFlag(ItemHasContents);
        connect(this, &Pontos::mudou, this, [this] { m_refazer = true; update(); });
    }
#define VETOR(n) \
    QVector4D p##n() const { return m_p[n]; } \
    void setP##n(const QVector4D &v) { if (m_p[n] != v) { m_p[n] = v; update(); emit mexeu(); } }
    VETOR(0) VETOR(1) VETOR(2) VETOR(3) VETOR(4) VETOR(5) VETOR(6) VETOR(7)
#undef VETOR

signals:
    void mudou();
    void mexeu();

protected:
    QSGNode *updatePaintNode(QSGNode *velho, UpdatePaintNodeData *) override
    {
        auto *no = static_cast<QSGGeometryNode *>(velho);
        if (m_vert.isEmpty() || m_frag.isEmpty() || m_quantos <= 0) {
            delete no;
            return nullptr;
        }
        if (!no || m_refazer) {
            delete no;
            m_refazer = false;
            const std::vector<Ponto> v = m_forma == u"oceano" ? oceano(m_quantos) : figura(m_quantos);
            auto *g = new QSGGeometry(atributos(), int(v.size()));
            g->setDrawingMode(QSGGeometry::DrawPoints);
            g->setVertexDataPattern(QSGGeometry::StaticPattern);
            std::memcpy(g->vertexData(), v.data(), v.size() * sizeof(Ponto));
            auto *m = new Material;
            m->vert = m_vert.toLocalFile();
            m->frag = m_frag.toLocalFile();
            no = new QSGGeometryNode;
            no->setGeometry(g);
            no->setMaterial(m);
            no->setFlags(QSGNode::OwnsGeometry | QSGNode::OwnsMaterial);
        }
        static_cast<Material *>(no->material())->p = m_p;
        no->markDirty(QSGNode::DirtyMaterial);
        return no;
    }

private:
    QString m_forma = QStringLiteral("figura");
    int m_quantos = 100000;
    QUrl m_vert, m_frag;
    std::array<QVector4D, VETORES> m_p;
    bool m_refazer = false;
};

class SputnikParticulas : public QQmlExtensionPlugin
{
    Q_OBJECT
    Q_PLUGIN_METADATA(IID QQmlExtensionInterface_iid)
public:
    void registerTypes(const char *uri) override { qmlRegisterType<Pontos>(uri, 1, 0, "Pontos"); }
};

#include "pontos.moc"
