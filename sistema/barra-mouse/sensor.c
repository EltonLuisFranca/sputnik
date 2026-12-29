// Módulo CFFI da Waybar, sem nada à vista: avisa quando o mouse para em cima de outros módulos dela.
// A Waybar não oferece isso para módulos "custom". Compile com sistema/compilar-barra.
//
//   "cffi/sputnik": {
//     "module_path": "<casa>/.local/share/sputnik/barra/libsputnikbarra.so",
//     "modulos": "custom-sputnik custom-media",
//     "comando": "<casa>/.local/share/sputnik/programa/sistema/barra-waybar mouse"
//   }
//
// Roda: comando <módulo> <largura da parte da barra onde ele está>
#include <gtk/gtk.h>
#include <string.h>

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

enum { MAXIMO = 8, ESPERA_MS = 130, PROCURAR_MS = 400, TENTATIVAS = 25 };

typedef struct {
    GtkWidget *raiz;
    char **modulos;
    char *comando;
    GtkWidget *caixas[MAXIMO];      // fica NULL sozinho se a Waybar destruir o módulo antes de nós
    guint procura, espera;
    int tentativas, alvo;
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

static gboolean avisar(gpointer dados) {
    Sensor *s = dados;
    s->espera = 0;
    GtkWidget *w = s->caixas[s->alvo];
    if (!w)
        return G_SOURCE_REMOVE;
    char *linha = g_strdup_printf("%s %s %d", s->comando, s->modulos[s->alvo], largura_do_pedaco(w));
    char **args = NULL;
    if (g_shell_parse_argv(linha, NULL, &args, NULL))
        g_spawn_async(NULL, args, NULL, G_SPAWN_SEARCH_PATH, NULL, NULL, NULL, NULL);
    g_strfreev(args);
    g_free(linha);
    return G_SOURCE_REMOVE;
}

static void largar(Sensor *s) {
    if (s->espera)
        g_source_remove(s->espera);
    s->espera = 0;
}

static gboolean cruzou(GtkWidget *w, GdkEventCrossing *e, gpointer dados) {
    Sensor *s = dados;
    if (e->detail == GDK_NOTIFY_INFERIOR)
        return FALSE;
    largar(s);
    if (e->type == GDK_ENTER_NOTIFY)
        for (int i = 0; i < MAXIMO; i++)
            if (s->caixas[i] == w) {
                s->alvo = i;
                s->espera = g_timeout_add(ESPERA_MS, avisar, s);    // só passando por cima não conta
            }
    return FALSE;       // o realce e os cliques continuam com a Waybar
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
        s->caixas[i] = caixa;
        g_object_add_weak_pointer(G_OBJECT(caixa), (gpointer *)&s->caixas[i]);
        gtk_widget_add_events(caixa, GDK_ENTER_NOTIFY_MASK | GDK_LEAVE_NOTIFY_MASK);
        g_signal_connect(caixa, "enter-notify-event", G_CALLBACK(cruzou), s);
        g_signal_connect(caixa, "leave-notify-event", G_CALLBACK(cruzou), s);
    }
    if (falta && ++s->tentativas < TENTATIVAS)
        return G_SOURCE_CONTINUE;
    s->procura = 0;
    return G_SOURCE_REMOVE;
}

void *wbcffi_init(const wbcffi_init_info *info, const wbcffi_config_entry *config, size_t quantas) {
    const char *modulos = "custom-sputnik", *comando = NULL;
    for (size_t i = 0; i < quantas; i++) {
        if (strcmp(config[i].key, "modulos") == 0)
            modulos = config[i].value;
        else if (strcmp(config[i].key, "comando") == 0)
            comando = config[i].value;
    }
    if (!comando)
        return NULL;
    Sensor *s = g_new0(Sensor, 1);
    s->raiz = GTK_WIDGET(info->get_root_widget(info->obj));
    s->modulos = g_strsplit(modulos, " ", MAXIMO);
    s->comando = g_strdup(comando);
    s->procura = g_timeout_add(PROCURAR_MS, procurar, s);   // os outros módulos ainda não existem
    return s;
}

void wbcffi_deinit(void *instancia) {
    Sensor *s = instancia;
    if (!s)
        return;
    largar(s);
    if (s->procura)
        g_source_remove(s->procura);
    for (int i = 0; i < MAXIMO; i++)
        if (s->caixas[i]) {
            g_signal_handlers_disconnect_by_data(s->caixas[i], s);
            g_object_remove_weak_pointer(G_OBJECT(s->caixas[i]), (gpointer *)&s->caixas[i]);
        }
    g_strfreev(s->modulos);
    g_free(s->comando);
    g_free(s);
}
