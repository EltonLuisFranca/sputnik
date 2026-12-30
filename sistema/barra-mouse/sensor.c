// Módulo CFFI da Waybar, sem nada próprio à vista. Faz o que os módulos "custom" dela não fazem:
// mede a parte da barra que a ilha vai cobrir e desenha a onda da voz no lugar do texto do
// "custom/sputnik" enquanto há voz, na cor que o CSS da barra dá a ele. No "custom/media", troca o ícone por
// barrinhas que dançam enquanto ele tem a classe "playing". Compile com sistema/compilar-barra.
//
//   "cffi/sputnik": {
//     "module_path": "<casa>/.local/share/sputnik/barra/libsputnikbarra.so",
//     "modulos": "custom-sputnik custom-media clock custom-notifications",
//     "comando": "<casa>/.local/share/sputnik/programa/sistema/barra-waybar medida",
//     "barrinhas": "redondas"      (opcional: mais grossas e de pontas redondas, na onda e na música)
//   }
//
// Roda: comando <largura da parte da barra onde os módulos estão>
#include <errno.h>
#include <glib-unix.h>
#include <gtk/gtk.h>
#include <math.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>

// Interface de resources/custom_modules/cffi_example/waybar_cffi_module.h, versão 1.
typedef struct wbcffi_module wbcffi_module;
typedef struct {
    wbcffi_module *obj;
    const char *waybar_version;
    GtkContainer *(*get_root_widget)(wbcffi_module *);
    void (*queue_update)(wbcffi_module *);
} wbcffi_init_info;
typedef struct {
    const char *key;
    const char *value;
} wbcffi_config_entry;
const size_t wbcffi_version = 1;

enum { MAXIMO = 8, PROCURAR_MS = 400, TENTATIVAS = 25, COMPASSO_MS = 40 };
enum { BANDAS = 64, LADO = 24, LIGAR_S = 3, LINHA_MAXIMA = 1 << 22 };
static const char ONDE[] = "custom-sputnik";        // o módulo onde a onda aparece
static const char MUSICA[] = "custom-media";        // e o das barrinhas da música
static const double VAO = 2;                        // o espaço entre as barrinhas

typedef struct {
    GtkWidget *raiz;
    char **modulos;
    char *comando, *socket;
    gboolean redondas;
    GtkWidget *caixas[MAXIMO];      // fica NULL sozinho se a Waybar destruir o módulo antes de nós
    guint procura;
    int tentativas;

    // A onda. `texto` é o rótulo do módulo; fica NULL sozinho, como as caixas.
    GtkWidget *texto;
    guint quadro, ligar, leitura;
    gint64 antes;
    int fd;
    GString *resto;
    gboolean escutando, voz;        // o estado mostra onda; há voz agora
    int quantas;
    double bandas[BANDAS], niveis[LADO];

    GtkWidget *musica;              // o rótulo do módulo de música; fica NULL sozinho
    guint compasso;                 // roda só com ela tocando
} Sensor;

typedef struct {
    const char *nome;
    GtkWidget *achado;
} Busca;

static void visitar(GtkWidget *w, gpointer dados) {
    Busca *b = dados;
    if (b->achado)
        return;
    if (g_strcmp0(gtk_widget_get_name(w), b->nome) == 0)
        b->achado = w;
    else if (GTK_IS_CONTAINER(w))
        gtk_container_forall(GTK_CONTAINER(w), visitar, b);
}

// O maior antepassado que ainda não é a barra de ponta a ponta.
static int largura_do_pedaco(GtkWidget *w) {
    int tudo = gtk_widget_get_allocated_width(gtk_widget_get_toplevel(w));
    for (GtkWidget *p; (p = gtk_widget_get_parent(w)) && gtk_widget_get_allocated_width(p) < tudo * 9 / 10;)
        w = p;
    return gtk_widget_get_allocated_width(w);
}

// Conta ao card a largura desse pedaço, de onde a ilha nasce. O mouse chega ao módulo antes do clique, e a
// largura só muda quando uma gaveta da barra abre ou fecha: quase nunca há o que contar.
static gboolean chegou(GtkWidget *w, GdkEventCrossing *e, gpointer dados) {
    (void)e;
    static int contada = 0;
    Sensor *s = dados;
    int largura = largura_do_pedaco(w);
    if (largura == contada)
        return FALSE;
    contada = largura;
    char *linha = g_strdup_printf("%s %d", s->comando, largura);
    char **args = NULL;
    if (g_shell_parse_argv(linha, NULL, &args, NULL))
        g_spawn_async(NULL, args, NULL, G_SPAWN_SEARCH_PATH, NULL, NULL, NULL, NULL);
    g_strfreev(args);
    g_free(linha);
    return FALSE;       // o realce e os cliques continuam com a Waybar
}

// ── a onda ──

// O maior valor das faixas que cabem na barrinha `i` das `n` de um lado. Os graves ficam no meio.
static double banda(const Sensor *s, int i, int n) {
    if (!s->escutando || !s->voz || !s->quantas)
        return 0;
    int de = i * s->quantas / n, ate = MAX(de + 1, (i + 1) * s->quantas / n);
    double maior = 0;
    for (int k = de; k < ate && k < s->quantas; k++)
        maior = MAX(maior, s->bandas[k]);
    return pow(CLAMP(maior, 0, 1), 0.7);        // a barra é baixa: realça a voz fraca
}

static double grossura(const Sensor *s) {
    return s->redondas ? 3 : 2;
}

static int de_um_lado(const Sensor *s, GtkWidget *w) {
    int cabem = (gtk_widget_get_allocated_width(w) - (s->redondas ? 0 : 6) + VAO) / (grossura(s) + VAO);
    return CLAMP((cabem + 1) / 2, 1, LADO);
}

static gboolean desenhar(GtkWidget *w, cairo_t *cr, gpointer dados) {
    Sensor *s = dados;
    if (!s->escutando)
        return FALSE;       // o texto da Waybar
    double l = gtk_widget_get_allocated_width(w), a = gtk_widget_get_allocated_height(w), alto = MIN(a - 6, s->redondas ? 15 : 20);
    double barra = grossura(s);
    GtkStyleContext *estilo = gtk_widget_get_style_context(w);
    GdkRGBA cor;
    gtk_render_background(estilo, cr, 0, 0, l, a);
    gtk_style_context_get_color(estilo, gtk_style_context_get_state(estilo), &cor);
    cairo_set_line_cap(cr, CAIRO_LINE_CAP_ROUND);
    int n = de_um_lado(s, w);
    for (int i = 1 - n; i < n; i++) {
        double v = s->niveis[ABS(i)], x = l / 2 + i * (barra + VAO), meia = MAX(0, v * alto - barra) / 2;
        double apaga = s->redondas ? 1 : 1 - 0.45 * ABS(i) / n;     // as pontas somem aos poucos
        for (int brilho = 1; brilho >= 0; brilho--) {   // um halo por trás, mais forte com a voz
            cairo_set_line_width(cr, brilho ? barra + 3 : barra);
            cairo_set_source_rgba(cr, cor.red, cor.green, cor.blue, cor.alpha * apaga * (brilho ? 0.28 * v : 1));
            cairo_move_to(cr, x, a / 2 - meia);
            cairo_line_to(cr, x, a / 2 + meia + 0.01);
            cairo_stroke(cr);
        }
    }
    return TRUE;
}

// Roda na taxa do monitor e só enquanto algo se mexe.
static gboolean andar(GtkWidget *w, GdkFrameClock *relogio, gpointer dados) {
    Sensor *s = dados;
    gint64 agora = gdk_frame_clock_get_frame_time(relogio);
    double dt = s->antes ? CLAMP((agora - s->antes) / 1e6, 0, 0.05) : 0.016;
    s->antes = agora;
    gboolean mexe = FALSE;
    int n = de_um_lado(s, w);
    for (int i = 0; i < LADO; i++) {
        double alvo = i < n ? banda(s, i, n) : 0;
        // sobe depressa, desce macio
        s->niveis[i] += (alvo - s->niveis[i]) * (1 - exp(-dt / (alvo > s->niveis[i] ? 0.025 : 0.09)));
        if (alvo > 0 || s->niveis[i] > 0.004)
            mexe = TRUE;
    }
    gtk_widget_queue_draw(w);
    if (mexe && s->escutando)
        return G_SOURCE_CONTINUE;
    memset(s->niveis, 0, sizeof s->niveis);
    s->quadro = 0;
    return G_SOURCE_REMOVE;
}

static void animar(Sensor *s) {
    if (!s->texto)
        return;
    if (!s->quadro) {
        s->antes = 0;
        s->quadro = gtk_widget_add_tick_callback(s->texto, andar, s, NULL);
    }
    gtk_widget_queue_draw(s->texto);
}

// ── a música ──

// Três barras do tamanho das do ícone, ou quatro redondas, que parecem ganhar vida. Não ouvem o som: é só um desenho.
static gboolean desenhar_musica(GtkWidget *w, cairo_t *cr, gpointer dados) {
    Sensor *s = dados;
    if (!s->compasso)
        return FALSE;       // o ícone da Waybar
    static const double RITMO[4][2] = {{5.3, 2.1}, {6.7, 3.4}, {4.6, 2.9}, {6.1, 2.5}};
    double l = gtk_widget_get_allocated_width(w), a = gtk_widget_get_allocated_height(w), t = g_get_monotonic_time() / 1e6;
    GtkStyleContext *estilo = gtk_widget_get_style_context(w);
    GdkRGBA cor;
    gtk_render_background(estilo, cr, 0, 0, l, a);
    gtk_style_context_get_color(estilo, gtk_style_context_get_state(estilo), &cor);
    gdk_cairo_set_source_rgba(cr, &cor);
    int quantas = s->redondas ? 4 : 3, passo = s->redondas ? 5 : 4;
    double x = floor(l / 2 - (quantas * passo - (passo - 3)) / 2.0), chao = floor(a / 2 + (s->redondas ? 7 : 5));
    for (int i = 0; i < quantas; i++) {
        double v = 0.58 + 0.27 * sin(t * RITMO[i][0] + i * 2) + 0.15 * sin(t * RITMO[i][1] * 3.7 + i);
        double alto = MAX(s->redondas ? 3 : 2, v * (s->redondas ? 14 : 12));
        if (s->redondas) {
            cairo_new_sub_path(cr);
            cairo_arc(cr, x + i * passo + 1.5, chao - alto + 1.5, 1.5, G_PI, 0);
            cairo_arc(cr, x + i * passo + 1.5, chao - 1.5, 1.5, 0, G_PI);
            cairo_close_path(cr);
        } else {
            cairo_rectangle(cr, x + i * passo, chao - alto, 3, alto);
        }
    }
    cairo_fill(cr);
    return TRUE;
}

static gboolean dancar(gpointer dados) {
    Sensor *s = dados;
    if (!s->musica) {
        s->compasso = 0;
        return G_SOURCE_REMOVE;
    }
    gtk_widget_queue_draw(s->musica);
    return G_SOURCE_CONTINUE;
}

// A Waybar troca a classe do módulo quando a música toca ou para.
static void conferir_musica(GtkWidget *w, gpointer dados) {
    Sensor *s = dados;
    gboolean animar = TRUE;
    g_object_get(gtk_widget_get_settings(w), "gtk-enable-animations", &animar, NULL);
    gboolean toca = animar && gtk_style_context_has_class(gtk_widget_get_style_context(w), "playing");
    if (toca == (s->compasso != 0))
        return;
    if (toca) {
        s->compasso = g_timeout_add(COMPASSO_MS, dancar, s);
    } else {
        g_source_remove(s->compasso);
        s->compasso = 0;
    }
    gtk_widget_queue_draw(w);
}

// O valor de uma chave numa linha JSON do cérebro, que escreve sem espaços. Dentro de um texto as aspas
// viriam com barra, então o que a pessoa disse não se confunde com uma chave.
static const char *valor(const char *linha, const char *chave) {
    const char *p = strstr(linha, chave);
    return p ? p + strlen(chave) : NULL;
}

static void entender(Sensor *s, const char *linha) {
    if (g_str_has_prefix(linha, "{\"t\":\"onda\"")) {
        const char *b = valor(linha, "\"b\":["), *v = valor(linha, "\"voz\":");
        s->quantas = 0;
        s->voz = v && *v == 't';
        while (b && *b && *b != ']' && s->quantas < BANDAS) {
            char *fim;
            double x = g_ascii_strtod(b, &fim);
            if (fim == b)
                break;
            s->bandas[s->quantas++] = x;
            b = *fim == ',' ? fim + 1 : fim;
        }
        if (s->escutando && s->voz)
            animar(s);
    } else if (g_str_has_prefix(linha, "{\"t\":\"estado\"")) {
        const char *e = valor(linha, "\"estado\":\"");
        gboolean sim = e && (g_str_has_prefix(e, "ouvindo\"") || g_str_has_prefix(e, "percebeu\""));
        if (sim != s->escutando) {
            s->escutando = sim;
            animar(s);
        }
    }
}

static gboolean ligar(gpointer dados);

static void desligar(Sensor *s) {
    if (s->fd >= 0)
        close(s->fd);
    s->fd = -1;
    g_string_truncate(s->resto, 0);
    if (s->escutando) {
        s->escutando = s->voz = FALSE;
        animar(s);
    }
}

static gboolean ler(gint fd, GIOCondition condicao, gpointer dados) {
    (void)condicao;
    Sensor *s = dados;
    char pedaco[16384];
    ssize_t n = read(fd, pedaco, sizeof pedaco);
    if (n < 0 && (errno == EAGAIN || errno == EINTR))
        return G_SOURCE_CONTINUE;
    if (n <= 0 || s->resto->len > LINHA_MAXIMA) {
        s->leitura = 0;
        desligar(s);
        s->ligar = g_timeout_add_seconds(LIGAR_S, ligar, s);
        return G_SOURCE_REMOVE;
    }
    g_string_append_len(s->resto, pedaco, n);
    char *inicio = s->resto->str, *fim;
    while ((fim = memchr(inicio, '\n', s->resto->str + s->resto->len - inicio))) {
        *fim = 0;
        entender(s, inicio);
        inicio = fim + 1;
    }
    g_string_erase(s->resto, 0, inicio - s->resto->str);
    return G_SOURCE_CONTINUE;
}

static gboolean ligar(gpointer dados) {
    Sensor *s = dados;
    static const char ola[] = "{\"t\":\"sincronizar\"}\n";
    struct sockaddr_un e = {.sun_family = AF_UNIX};
    g_strlcpy(e.sun_path, s->socket, sizeof e.sun_path);
    s->fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0);
    if (s->fd < 0 || connect(s->fd, (struct sockaddr *)&e, sizeof e) < 0
        || send(s->fd, ola, sizeof ola - 1, MSG_NOSIGNAL) != (ssize_t)sizeof ola - 1) {
        desligar(s);
        if (s->ligar)
            return G_SOURCE_CONTINUE;
        s->ligar = g_timeout_add_seconds(LIGAR_S, ligar, s);
        return G_SOURCE_REMOVE;
    }
    s->ligar = 0;
    s->leitura = g_unix_fd_add(s->fd, G_IO_IN | G_IO_HUP | G_IO_ERR, ler, s);
    return G_SOURCE_REMOVE;
}

static gboolean procurar(gpointer dados) {
    Sensor *s = dados;
    GtkWidget *topo = gtk_widget_get_toplevel(s->raiz);
    gboolean falta = FALSE;
    for (int i = 0; i < MAXIMO && s->modulos[i]; i++) {
        if (s->caixas[i])
            continue;
        Busca b = {s->modulos[i], NULL};
        if (GTK_IS_WINDOW(topo))
            visitar(topo, &b);
        GtkWidget *caixa = b.achado;
        while (caixa && !GTK_IS_EVENT_BOX(caixa))
            caixa = gtk_widget_get_parent(caixa);
        if (!caixa) {
            falta = TRUE;
            continue;
        }
        if (!s->texto && GTK_IS_LABEL(b.achado) && strcmp(s->modulos[i], ONDE) == 0) {
            s->texto = b.achado;
            g_object_add_weak_pointer(G_OBJECT(s->texto), (gpointer *)&s->texto);
            g_signal_connect(s->texto, "draw", G_CALLBACK(desenhar), s);
            ligar(s);
        }
        if (!s->musica && GTK_IS_LABEL(b.achado) && strcmp(s->modulos[i], MUSICA) == 0) {
            s->musica = b.achado;
            g_object_add_weak_pointer(G_OBJECT(s->musica), (gpointer *)&s->musica);
            g_signal_connect(s->musica, "draw", G_CALLBACK(desenhar_musica), s);
            g_signal_connect(s->musica, "style-updated", G_CALLBACK(conferir_musica), s);
            conferir_musica(s->musica, s);
        }
        s->caixas[i] = caixa;
        g_object_add_weak_pointer(G_OBJECT(caixa), (gpointer *)&s->caixas[i]);
        gtk_widget_add_events(caixa, GDK_ENTER_NOTIFY_MASK);
        g_signal_connect(caixa, "enter-notify-event", G_CALLBACK(chegou), s);
    }
    if (falta && ++s->tentativas < TENTATIVAS)
        return G_SOURCE_CONTINUE;
    s->procura = 0;
    return G_SOURCE_REMOVE;
}

void *wbcffi_init(const wbcffi_init_info *info, const wbcffi_config_entry *config, size_t quantas) {
    const char *modulos = "custom-sputnik", *comando = NULL, *socket = NULL;
    gboolean redondas = FALSE;
    for (size_t i = 0; i < quantas; i++) {
        if (strcmp(config[i].key, "modulos") == 0)
            modulos = config[i].value;
        else if (strcmp(config[i].key, "comando") == 0)
            comando = config[i].value;
        else if (strcmp(config[i].key, "barrinhas") == 0)
            redondas = strcmp(config[i].value, "redondas") == 0;
        else if (strcmp(config[i].key, "socket") == 0)      // só para testes
            socket = config[i].value;
    }
    if (!comando)
        return NULL;
    Sensor *s = g_new0(Sensor, 1);
    s->raiz = GTK_WIDGET(info->get_root_widget(info->obj));
    s->modulos = g_strsplit(modulos, " ", MAXIMO);
    s->comando = g_strdup(comando);
    s->redondas = redondas;
    s->socket = socket ? g_strdup(socket) : g_build_filename(g_get_user_runtime_dir(), "sputnik", "cerebro.sock", NULL);
    s->resto = g_string_new(NULL);
    s->fd = -1;
    s->procura = g_timeout_add(PROCURAR_MS, procurar, s);   // os outros módulos ainda não existem
    return s;
}

void wbcffi_deinit(void *instancia) {
    Sensor *s = instancia;
    if (!s)
        return;
    if (s->procura)
        g_source_remove(s->procura);
    if (s->ligar)
        g_source_remove(s->ligar);
    if (s->leitura)
        g_source_remove(s->leitura);
    if (s->texto) {
        if (s->quadro)
            gtk_widget_remove_tick_callback(s->texto, s->quadro);
        g_signal_handlers_disconnect_by_data(s->texto, s);
        g_object_remove_weak_pointer(G_OBJECT(s->texto), (gpointer *)&s->texto);
    }
    if (s->compasso)
        g_source_remove(s->compasso);
    if (s->musica) {
        g_signal_handlers_disconnect_by_data(s->musica, s);
        g_object_remove_weak_pointer(G_OBJECT(s->musica), (gpointer *)&s->musica);
    }
    if (s->fd >= 0)
        close(s->fd);
    g_string_free(s->resto, TRUE);
    g_free(s->socket);
    for (int i = 0; i < MAXIMO; i++)
        if (s->caixas[i]) {
            g_signal_handlers_disconnect_by_data(s->caixas[i], s);
            g_object_remove_weak_pointer(G_OBJECT(s->caixas[i]), (gpointer *)&s->caixas[i]);
        }
    g_strfreev(s->modulos);
    g_free(s->comando);
    g_free(s);
}
