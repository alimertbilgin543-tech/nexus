"""Çevrimdışı arayüz metinleri. Sütun sırası LANGUAGES ile aynıdır."""

import re
from functools import lru_cache

from nexus.core.extra_labels import EXTRA_LABELS
from nexus.core.languages import LANGUAGES

_ROWS = """Ekler:|Attachments:|附件：|अटैचमेंट:|Adjuntos:|Pièces jointes :|المرفقات:|সংযুক্তি:|Anexos:
Saatlik|Hourly|每小时|हर घंटे|Cada hora|Toutes les heures|كل ساعة|প্রতি ঘণ্টায়|A cada hora
Günlük|Daily|每天|प्रतिदिन|Cada día|Tous les jours|يوميًا|প্রতিদিন|Diariamente
Haftalık|Weekly|每周|हर सप्ताह|Cada semana|Chaque semaine|أسبوعيًا|প্রতি সপ্তাহে|Semanalmente
Evet|Yes|是|हाँ|Sí|Oui|نعم|হ্যাঁ|Sim
Hayır|No|否|नहीं|No|Non|لا|না|Não
İnceleme|Inspector|检查器|निरीक्षक|Inspector|Inspecteur|المعاينة|পরিদর্শক|Inspetor
Mat siyah|Matte black|哑光黑|मैट ब्लैक|Negro mate|Noir mat|أسود مطفي|ম্যাট কালো|Preto fosco
Beyaz|White|白色|सफ़ेद|Blanco|Blanc|أبيض|সাদা|Branco
Nereden başlayalım?|Where shall we start?|从哪里开始？|कहाँ से शुरू करें?|¿Por dónde empezamos?|Par où commencer ?|من أين نبدأ؟|কোথা থেকে শুরু করব?|Por onde começamos?
Yan panel|Sidebar|侧边栏|साइडबार|Barra lateral|Panneau latéral|الشريط الجانبي|সাইডবার|Barra lateral
Son sohbetler|Recent chats|最近的对话|हाल की चैट|Chats recientes|Discussions récentes|المحادثات الأخيرة|সাম্প্রতিক চ্যাট|Conversas recentes
Kod bloğu|Code block|代码块|कोड ब्लॉक|Bloque de código|Bloc de code|كتلة تعليمات برمجية|কোড ব্লক|Bloco de código
Yeni sohbet|New chat|新对话|नई चैट|Nuevo chat|Nouvelle discussion|محادثة جديدة|নতুন চ্যাট|Nova conversa
Yeni sayfa|New page|新篇章|नया पन्ना|Nueva página|Nouvelle page|صفحة جديدة|নতুন পাতা|Nova página
Özetle ve yeni sohbet|Summarize and restart|总结并新建对话|सारांश और नई चैट|Resumir y empezar|Résumer et recommencer|تلخيص وبدء محادثة|সারাংশ ও নতুন চ্যাট|Resumir e recomeçar
Araçlar|Tools|工具|टूल|Herramientas|Outils|الأدوات|সরঞ্জাম|Ferramentas
GEÇMİŞ|HISTORY|历史记录|इतिहास|HISTORIAL|HISTORIQUE|السجل|ইতিহাস|HISTÓRICO
Sohbetlerde ara…|Search chats…|搜索对话…|चैट खोजें…|Buscar chats…|Rechercher…|بحث في المحادثات…|চ্যাট খুঁজুন…|Buscar conversas…
Bu sohbette ara…|Find in chat…|在对话中查找…|चैट में खोजें…|Buscar en el chat…|Chercher ici…|بحث هنا…|চ্যাটে খুঁজুন…|Buscar nesta conversa…
Eşleşen sohbet yok|No matching chats|没有匹配的对话|कोई चैट नहीं मिली|Sin resultados|Aucun résultat|لا توجد نتائج|কোনো ফল নেই|Sem resultados
Gizlilik|Privacy|隐私|गोपनीयता|Privacidad|Confidentialité|الخصوصية|গোপনীয়তা|Privacidade
Ayarlar|Settings|设置|सेटिंग्स|Ajustes|Paramètres|الإعدادات|সেটিংস|Configurações
Kıyı|Coast|海岸|तट|Costa|Rivage|ساحل|উপকূল|Costa
Keten|Linen|亚麻|लिनन|Lino|Lin|كتان|লিনেন|Linho
Grafit|Graphite|石墨|ग्रेफाइट|Grafito|Graphite|غرافيت|গ্রাফাইট|Grafite
Web doğrula|Web check|联网核查|वेब जाँच|Verificar web|Vérif. web|تحقق عبر الويب|ওয়েব যাচাই|Verificar web
Konuşmalar bu cihazda saklanır|Chats are stored on this device|对话保存在此设备上|चैट इस डिवाइस पर रहती हैं|Chats guardados en este equipo|Discussions stockées sur cet appareil|المحادثات محفوظة على هذا الجهاز|চ্যাট এই ডিভাইসে থাকে|Conversas salvas neste aparelho
Dosya ekle|Attach file|添加文件|फ़ाइल जोड़ें|Adjuntar archivo|Joindre un fichier|إرفاق ملف|ফাইল যোগ করুন|Anexar arquivo
Ekran görüntüsü al|Take screenshot|截屏|स्क्रीनशॉट लें|Capturar pantalla|Capturer l’écran|التقاط الشاشة|স্ক্রিনশট নিন|Capturar tela
Şablonları aç|Open templates|打开模板|टेम्पलेट खोलें|Abrir plantillas|Ouvrir les modèles|فتح القوالب|টেমপ্লেট খুলুন|Abrir modelos
Nexus’a mesaj yazın…|Message Nexus…|给 Nexus 发消息…|Nexus को संदेश लिखें…|Escribe a Nexus…|Écrire à Nexus…|اكتب رسالة إلى Nexus…|Nexus-কে লিখুন…|Enviar mensagem ao Nexus…
Gönder|Send|发送|भेजें|Enviar|Envoyer|إرسال|পাঠান|Enviar
Durdur|Stop|停止|रोकें|Parar|Arrêter|إيقاف|থামান|Parar
Sesi durdur|Stop audio|停止播放|आवाज़ रोकें|Detener audio|Arrêter le son|إيقاف الصوت|অডিও থামান|Parar áudio
Mikrofon|Microphone|麦克风|माइक्रोफ़ोन|Micrófono|Microphone|الميكروفون|মাইক্রোফোন|Microfone
Sıcaklık|Temperature|温度|तापमान|Temperatura|Température|الحرارة|তাপমাত্রা|Temperatura
Otomatik ses|Auto voice|自动朗读|ऑटो आवाज़|Voz auto.|Voix auto.|صوت تلقائي|স্বয়ংক্রিয় কণ্ঠ|Voz auto.
Eller serbest|Hands-free|免提|हैंड्स-फ़्री|Manos libres|Mains libres|دون لمس|হাত ছাড়া|Mãos livres
Hazır|Ready|就绪|तैयार|Listo|Prêt|جاهز|প্রস্তুত|Pronto
Bağlam|Context|上下文|संदर्भ|Contexto|Contexte|السياق|প্রসঙ্গ|Contexto
Taslak|Draft|草稿|ड्राफ़्ट|Borrador|Brouillon|مسودة|খসড়া|Rascunho
istek|requests|条请求|अनुरोध|solicitudes|requêtes|طلبات|অনুরোধ|pedidos
Siz|You|你|आप|Tú|Vous|أنت|আপনি|Você
Düşünüyor…|Thinking…|思考中…|सोच रहा है…|Pensando…|Réflexion…|جارٍ التفكير…|ভাবছে…|Pensando…
Düşünce süreci|Reasoning|思考过程|विचार प्रक्रिया|Razonamiento|Raisonnement|التفكير|চিন্তাপ্রক্রিয়া|Raciocínio
Yanıt hazırlanıyor…|Preparing reply…|正在准备回答…|जवाब तैयार हो रहा है…|Preparando respuesta…|Préparation…|جارٍ إعداد الرد…|উত্তর তৈরি হচ্ছে…|Preparando resposta…
Yanıt yazılıyor…|Writing…|正在输出…|लिख रहा है…|Escribiendo…|Rédaction…|جارٍ الكتابة…|লিখছে…|Escrevendo…
Yanıt üretiliyor…|Generating…|生成中…|जवाब बन रहा है…|Generando…|Génération…|جارٍ التوليد…|উত্তর তৈরি হচ্ছে…|Gerando…
Yanıt tamamlandı|Reply complete|已回答|उत्तर पूरा हुआ|Respuesta completa|Réponse terminée|اكتمل الرد|উত্তর সম্পূর্ণ|Resposta concluída
Yanıt durduruldu|Stopped|已停止|रोक दिया गया|Detenido|Arrêté|تم الإيقاف|থামানো হয়েছে|Interrompido
Mikrofon dinleniyor…|Listening…|正在聆听…|सुन रहा है…|Escuchando…|Écoute…|جارٍ الاستماع…|শুনছি…|Ouvindo…
Kopyala|Copy|复制|कॉपी करें|Copiar|Copier|نسخ|কপি|Copiar
Yanıtı kopyala|Copy reply|复制回答|उत्तर कॉपी करें|Copiar respuesta|Copier la réponse|نسخ الرد|উত্তর কপি করুন|Copiar resposta
Dosyaya kaydet|Save to file|保存到文件|फ़ाइल में सहेजें|Guardar en archivo|Enregistrer le fichier|حفظ في ملف|ফাইলে রাখুন|Salvar em arquivo
Yeniden üret|Regenerate|重新生成|दोबारा बनाएँ|Regenerar|Régénérer|إعادة التوليد|আবার তৈরি করুন|Gerar novamente
Sesli oku|Read aloud|朗读|पढ़कर सुनाएँ|Leer en voz alta|Lire à voix haute|قراءة بصوت عالٍ|পড়ে শোনান|Ler em voz alta
Düzenle ve tekrar gönder|Edit and resend|编辑并重发|संपादित कर फिर भेजें|Editar y reenviar|Modifier et renvoyer|تعديل وإعادة الإرسال|সম্পাদনা করে পাঠান|Editar e reenviar
Önizle|Preview|预览|पूर्वावलोकन|Vista previa|Aperçu|معاينة|প্রাকদর্শন|Prévia
Yerel bilgi bankası|Local knowledge base|本地知识库|स्थानीय ज्ञान भंडार|Base local|Base locale|قاعدة المعرفة المحلية|স্থানীয় জ্ঞানভান্ডার|Base local
Planlı görevler|Scheduled tasks|定时任务|निर्धारित कार्य|Tareas programadas|Tâches planifiées|المهام المجدولة|নির্ধারিত কাজ|Tarefas agendadas
İstem şablonları|Prompt templates|提示词模板|प्रॉम्प्ट टेम्पलेट|Plantillas de instrucciones|Modèles de requête|قوالب الأوامر|প্রম্পট টেমপ্লেট|Modelos de prompt
Son değişikliği geri al|Undo last change|撤销上次更改|पिछला बदलाव हटाएँ|Deshacer último cambio|Annuler le dernier changement|تراجع عن آخر تعديل|শেষ পরিবর্তন ফেরান|Desfazer última alteração
Dosya değişiklik geçmişi|File history|文件历史|फ़ाइल इतिहास|Historial de archivos|Historique des fichiers|سجل الملفات|ফাইলের ইতিহাস|Histórico de arquivos
Denetim kayıtları|Audit log|审计日志|ऑडिट लॉग|Registro de auditoría|Journal d’audit|سجل التدقيق|অডিট লগ|Registro de auditoria
Dışa aktar|Export|导出|निर्यात|Exportar|Exporter|تصدير|রপ্তানি|Exportar
Sohbeti sil|Delete chat|删除对话|चैट हटाएँ|Eliminar chat|Supprimer la discussion|حذف المحادثة|চ্যাট মুছুন|Excluir conversa
Sohbeti sabitle|Pin chat|置顶对话|चैट पिन करें|Fijar chat|Épingler|تثبيت المحادثة|চ্যাট পিন করুন|Fixar conversa
Sabitlemeyi kaldır|Unpin|取消置顶|पिन हटाएँ|Desfijar|Désépingler|إلغاء التثبيت|পিন খুলুন|Desafixar
Ekleri temizle|Clear attachments|清空附件|अटैचमेंट हटाएँ|Quitar adjuntos|Retirer les pièces jointes|مسح المرفقات|সংযুক্তি সরান|Remover anexos
Ollama bağlı|Ollama connected|Ollama 已连接|Ollama जुड़ा है|Ollama conectado|Ollama connecté|Ollama متصل|Ollama সংযুক্ত|Ollama conectado
Ollama bağlantısı yok|Ollama offline|Ollama 离线|Ollama ऑफ़लाइन|Ollama sin conexión|Ollama hors ligne|Ollama غير متصل|Ollama অফলাইন|Ollama offline
Bağlantı denetleniyor…|Connecting…|连接中…|कनेक्ट हो रहा है…|Conectando…|Connexion…|جارٍ الاتصال…|সংযোগ হচ্ছে…|Conectando…
Bağlantı|Connection|连接|कनेक्शन|Conexión|Connexion|الاتصال|সংযোগ|Conexão
Dil|Language|语言|भाषा|Idioma|Langue|اللغة|ভাষা|Idioma
Modeller|Models|模型|मॉडल|Modelos|Modèles|النماذج|মডেল|Modelos
Yanıtlar|Replies|回答|जवाब|Respuestas|Réponses|الردود|উত্তর|Respostas
Ses ve sistem|Audio and system|音频与系统|आवाज़ और सिस्टम|Audio y sistema|Son et système|الصوت والنظام|অডিও ও সিস্টেম|Áudio e sistema
Erişim|Access|访问|पहुँच|Acceso|Accès|الوصول|অ্যাক্সেস|Acesso
Yerel model|Local model|本地模型|स्थानीय मॉडल|Modelo local|Modèle local|نموذج محلي|স্থানীয় মডেল|Modelo local
Yenile|Refresh|刷新|रीफ़्रेश|Actualizar|Actualiser|تحديث|রিফ্রেশ|Atualizar
LLM sağlayıcısı|LLM provider|模型提供商|LLM प्रदाता|Proveedor LLM|Fournisseur LLM|موفر النموذج|LLM প্রদানকারী|Provedor LLM
Ollama (yerel)|Ollama (local)|Ollama（本地）|Ollama (स्थानीय)|Ollama (local)|Ollama (local)|Ollama (محلي)|Ollama (স্থানীয়)|Ollama (local)
OpenAI uyumlu API|OpenAI-compatible API|兼容 OpenAI 的 API|OpenAI संगत API|API compatible con OpenAI|API compatible OpenAI|واجهة متوافقة مع OpenAI|OpenAI সামঞ্জস্যপূর্ণ API|API compatível com OpenAI
API adresi|API URL|API 地址|API पता|URL de API|URL de l’API|عنوان API|API ঠিকানা|URL da API
Harici model|External model|外部模型|बाहरी मॉडल|Modelo externo|Modèle externe|نموذج خارجي|বাহ্যিক মডেল|Modelo externo
API anahtarı|API key|API 密钥|API कुंजी|Clave API|Clé API|مفتاح API|API কী|Chave de API
Ana modeli kullan|Use main model|使用主模型|मुख्य मॉडल चुनें|Usar modelo principal|Modèle principal|استخدام النموذج الرئيسي|প্রধান মডেল ব্যবহার করুন|Usar modelo principal
Hızlı yönlendirme modeli|Routing model|路由模型|रूटिंग मॉडल|Modelo de enrutamiento|Modèle de routage|نموذج التوجيه|রাউটিং মডেল|Modelo de roteamento
Kod modeli|Code model|代码模型|कोड मॉडल|Modelo de código|Modèle de code|نموذج البرمجة|কোড মডেল|Modelo de código
Görsel modeli|Vision model|视觉模型|विज़न मॉडल|Modelo de visión|Modèle visuel|نموذج الرؤية|ভিশন মডেল|Modelo de visão
İlk yanıt süresi (sn)|First output timeout (s)|首个输出超时（秒）|पहले उत्तर की सीमा (से.)|Espera inicial (s)|Délai de démarrage (s)|مهلة أول استجابة (ث)|প্রথম উত্তরের সময়সীমা (সেকেন্ড)|Tempo até a primeira saída (s)
Konuşma sonu sessizliği (sn)|End of speech silence (s)|结束说话静音时长（秒）|वाक्य अंत का मौन (से.)|Silencio final (s)|Silence de fin (s)|صمت نهاية الكلام (ث)|কথা শেষের নীরবতা (সেকেন্ড)|Silêncio final (s)
Yanıt çeşitliliği|Temperature|温度|तापमान|Temperatura|Température|الحرارة|তাপমাত্রা|Temperatura
Bağlam uzunluğu (num_ctx)|Context size (num_ctx)|上下文长度 (num_ctx)|संदर्भ सीमा (num_ctx)|Contexto (num_ctx)|Contexte (num_ctx)|السياق (num_ctx)|প্রসঙ্গ (num_ctx)|Contexto (num_ctx)
En uzun yanıt (token)|Max output tokens|最大输出令牌数|अधिकतम टोकन|Máximo de tokens|Jetons maximum|أقصى عدد رموز|সর্বোচ্চ টোকেন|Máximo de tokens
Ek sistem istemi|Extra system prompt|补充系统提示词|अतिरिक्त सिस्टम निर्देश|Instrucción adicional|Instruction système|تعليمات النظام|সিস্টেম নির্দেশনা|Instrução adicional
Bilgi bankası modeli|Embedding model|嵌入模型|एम्बेडिंग मॉडल|Modelo de vectores|Modèle vectoriel|نموذج التضمين|এম্বেডিং মডেল|Modelo de embeddings
Çoklu ajan|Multi-agent|多智能体|बहु एजेंट|Multiagente|Multi-agents|وكلاء متعددون|একাধিক এজেন্ট|Multiagente
Karmaşık isteklerde uzman ajanlarla gözden geçir|Review complex requests with specialist agents|由专家智能体复核复杂请求|जटिल अनुरोधों की विशेषज्ञ समीक्षा|Revisar solicitudes complejas con agentes|Faire vérifier les demandes complexes|مراجعة الطلبات المعقدة مع وكلاء متخصصين|জটিল অনুরোধ বিশেষজ্ঞ দিয়ে যাচাই করুন|Revisar solicitações complexas com agentes
Ses tanıma|Speech recognition|语音识别|वाक् पहचान|Reconocimiento de voz|Reconnaissance vocale|التعرف على الكلام|কথা শনাক্তকরণ|Reconhecimento de voz
Otomatik: Vosk, sonra Google|Auto: Vosk, then Google|自动：先 Vosk 后 Google|पहले Vosk, फिर Google|Automático: Vosk y luego Google|Auto : Vosk puis Google|تلقائي: Vosk ثم Google|আগে Vosk, পরে Google|Auto: Vosk e depois Google
Yerel Vosk|Local Vosk|本地 Vosk|स्थानीय Vosk|Vosk local|Vosk local|Vosk محلي|স্থানীয় Vosk|Vosk local
Sesli yanıt|Voice reply|语音回复|आवाज़ में उत्तर|Respuesta de voz|Réponse vocale|الرد الصوتي|কণ্ঠে উত্তর|Resposta por voz
Yanıtları sesli oku|Read replies aloud|朗读回答|जवाब पढ़ें|Leer respuestas en voz alta|Lire les réponses à haute voix|قراءة الردود بصوت عالٍ|উত্তর পড়ে শোনান|Ler respostas em voz alta
Sistem tepsisi|System tray|系统托盘|सिस्टम ट्रे|Bandeja del sistema|Zone de notification|علبة النظام|সিস্টেম ট্রে|Bandeja do sistema
Pencere kapatılınca sistem tepsisinde çalışmaya devam et|Keep running in tray on close|关闭后在托盘运行|बंद होने पर ट्रे में चलाएँ|Mantener en la bandeja al cerrar|Rester actif après fermeture|متابعة التشغيل عند الإغلاق|বন্ধ করলে ট্রেতে চালু রাখুন|Continuar na bandeja ao fechar
Global kısayol|Global shortcut|全局快捷键|ग्लोबल शॉर्टकट|Atajo global|Raccourci global|اختصار عام|গ্লোবাল শর্টকাট|Atalho global
Pencere kısayolu|Window shortcut|窗口快捷键|विंडो शॉर्टकट|Atajo de ventana|Raccourci fenêtre|اختصار النافذة|উইন্ডো শর্টকাট|Atalho da janela
Global kısayolu etkinleştir|Enable global shortcut|启用全局快捷键|ग्लोबल शॉर्टकट चालू करें|Activar atajo global|Activer le raccourci global|تفعيل الاختصار العام|গ্লোবাল শর্টকাট চালু করুন|Ativar atalho global
Klasör ekle…|Add folder…|添加文件夹…|फ़ोल्डर जोड़ें…|Añadir carpeta…|Ajouter un dossier…|إضافة مجلد…|ফোল্ডার যোগ করুন…|Adicionar pasta…
Seçileni kaldır|Remove selected|移除所选|चयन हटाएँ|Quitar selección|Retirer la sélection|إزالة المحدد|নির্বাচিতটি সরান|Remover seleção
Sistem tanılama|Diagnostics|系统诊断|सिस्टम जाँच|Diagnóstico|Diagnostic|التشخيص|সিস্টেম পরীক্ষা|Diagnóstico
Kaydet|Save|保存|सहेजें|Guardar|Enregistrer|حفظ|সংরক্ষণ|Salvar
Vazgeç|Cancel|取消|रद्द करें|Cancelar|Annuler|إلغاء|বাতিল|Cancelar
İptal|Cancel|取消|रद्द करें|Cancelar|Annuler|إلغاء|বাতিল|Cancelar
Sil|Delete|删除|हटाएँ|Eliminar|Supprimer|حذف|মুছুন|Excluir
Kapat|Close|关闭|बंद करें|Cerrar|Fermer|إغلاق|বন্ধ করুন|Fechar
Evet, onayla|Approve|批准|मंज़ूर करें|Aprobar|Approuver|موافقة|অনুমোদন|Aprovar
Hayır, iptal et|Decline|拒绝|अस्वीकार करें|Rechazar|Refuser|رفض|প্রত্যাখ্যান|Recusar
Ayarlar kaydedildi|Settings saved|设置已保存|सेटिंग्स सहेजी गईं|Ajustes guardados|Paramètres enregistrés|تم حفظ الإعدادات|সেটিংস সংরক্ষিত|Configurações salvas
Ayarlar kaydedildi.|Settings saved.|设置已保存。|सेटिंग्स सहेजी गईं।|Ajustes guardados.|Paramètres enregistrés.|تم حفظ الإعدادات.|সেটিংস সংরক্ষিত।|Configurações salvas.
Model adları; birden fazlasını virgülle ayırın|Separate model names with commas|用逗号分隔模型名称|मॉडल नाम अल्पविराम से अलग करें|Separa los modelos con comas|Séparez les noms par des virgules|افصل أسماء النماذج بفواصل|মডেলের নাম কমা দিয়ে আলাদা করুন|Separe os nomes por vírgulas
Ek sistem talimatı (isteğe bağlı)|Optional system instructions|附加系统指令（可选）|वैकल्पिक सिस्टम निर्देश|Instrucciones opcionales|Instructions facultatives|تعليمات اختيارية|ঐচ্ছিক নির্দেশনা|Instruções opcionais
Kayıtlı anahtar korunur; yenilemek için yeni anahtar girin|Leave blank to keep saved key|留空保留原密钥|पुरानी कुंजी के लिए खाली छोड़ें|Deja vacío para conservar la clave|Laisser vide pour garder la clé|اتركه فارغًا للاحتفاظ بالمفتاح|পুরোনো কী রাখতে খালি রাখুন|Deixe vazio para manter a chave
API anahtarı (keyring varsa güvenli saklanır)|API key (uses keyring if available)|API 密钥（优先使用密钥环）|API कुंजी (यदि उपलब्ध हो तो keyring)|Clave API (usa keyring si existe)|Clé API (keyring si disponible)|مفتاح API (باستخدام keyring عند توفره)|API কী (keyring থাকলে ব্যবহৃত হবে)|Chave de API (keyring se disponível)
Yeni ve boş sohbet hazır|New chat ready|新对话已就绪|नई चैट तैयार|Nuevo chat listo|Nouvelle discussion prête|محادثة جديدة جاهزة|নতুন চ্যাট প্রস্তুত|Nova conversa pronta
Sohbet açıldı|Chat opened|已打开对话|चैट खुली|Chat abierto|Discussion ouverte|فُتحت المحادثة|চ্যাট খোলা হয়েছে|Conversa aberta
Sohbet silindi|Chat deleted|已删除对话|चैट हटाई गई|Chat eliminado|Discussion supprimée|تم حذف المحادثة|চ্যাট মুছে ফেলা হয়েছে|Conversa excluída
Model bulunamadı|No model found|没有找到模型|मॉडल नहीं मिला|Modelo no encontrado|Aucun modèle|لا يوجد نموذج|মডেল পাওয়া যায়নি|Nenhum modelo
Modeller yükleniyor…|Loading models…|载入模型…|मॉडल लोड हो रहे हैं…|Cargando modelos…|Chargement des modèles…|تحميل النماذج…|মডেল লোড হচ্ছে…|Carregando modelos…
İlk kurulum yönergesi|Setup guide|安装指南|सेटअप गाइड|Guía de inicio|Guide d’installation|دليل الإعداد|সেটআপ নির্দেশিকা|Guia de configuração
Yanıt devam ediyor. Sonraki mesajınızı yazabilirsiniz…|Write your next message…|可输入下一条消息…|अगला संदेश लिखें…|Escribe tu siguiente mensaje…|Écrivez votre prochain message…|اكتب رسالتك التالية…|পরের বার্তা লিখুন…|Escreva a próxima mensagem…
İlk metin veya düşünce parçası gelince sayaç durur.|The timer stops at the first text or reasoning output.|首次收到正文或思考内容后停止计时。|पहला उत्तर या विचार मिलते ही समय सीमा हट जाती है।|El plazo termina al recibir texto o razonamiento.|Le délai prend fin dès le premier texte ou raisonnement.|يتوقف المؤقت عند بدء النص أو التفكير.|প্রথম লেখা বা ভাবনা এলেই সময় গণনা থামে।|A contagem termina no primeiro texto ou raciocínio.
Model zamanında başlamadı. Ayarlardan bekleme süresini artırabilirsiniz.|The model did not start in time. Increase the timeout in Settings.|模型启动超时，请在设置中增加等待时间。|मॉडल समय पर शुरू नहीं हुआ। सेटिंग्स में समय बढ़ाएँ।|El modelo tardó demasiado. Amplía la espera en Ajustes.|Le modèle a tardé à démarrer. Augmentez le délai dans les paramètres.|لم يبدأ النموذج في الوقت المحدد. زد المهلة في الإعدادات.|মডেল সময়মতো শুরু হয়নি। সেটিংসে সময় বাড়ান।|O modelo não iniciou a tempo. Aumente o limite nas configurações.
Onay zaman aşımına uğradı|Approval timed out|确认超时|अनुमोदन समय समाप्त|Tiempo de aprobación agotado|Délai d’approbation dépassé|انتهت مهلة الموافقة|অনুমোদনের সময় শেষ|Tempo de aprovação esgotado
Özetle ve yeni sohbete geç|Summarize and start new chat|总结并新建对话|सारांश और नई चैट|Resumir y abrir otro chat|Résumer et recommencer|لخص وابدأ محادثة|সারাংশ ও নতুন চ্যাট|Resumir e iniciar conversa
Bağlam dolmak üzere.|Context nearly full.|上下文即将用尽。|संदर्भ भर रहा है।|Contexto casi lleno.|Contexte presque plein.|السياق شبه ممتلئ.|প্রসঙ্গ প্রায় পূর্ণ।|Contexto quase cheio.
Sohbet listesini yenile|Refresh chats|刷新对话|चैट रीफ़्रेश करें|Actualizar chats|Actualiser les discussions|تحديث المحادثات|চ্যাট রিফ্রেশ|Atualizar conversas
Yalnızca izinli klasörlerde dosya erişimi verilir.|File access is limited to the folders below.|文件访问仅限以下文件夹。|केवल नीचे के फ़ोल्डरों तक पहुँच है।|Acceso limitado a las carpetas siguientes.|Accès limité aux dossiers ci-dessous.|الملفات متاحة فقط في المجلدات أدناه.|শুধু নিচের ফোল্ডারগুলিতে প্রবেশাধিকার।|Acesso limitado às pastas abaixo.
PowerShell bu klasörlerin dışında çalışabilir. Her komut ayrıca onay gerektirir.|PowerShell can run outside these folders. Each command requires approval.|PowerShell 可在目录外运行，每条命令均需批准。|PowerShell इन फ़ोल्डरों के बाहर चल सकता है। हर आदेश की अनुमति ज़रूरी है।|PowerShell puede operar fuera de estas carpetas. Cada comando requiere aprobación.|PowerShell peut agir hors de ces dossiers. Chaque commande doit être approuvée.|يمكن أن يعمل PowerShell خارج هذه المجلدات. كل أمر يحتاج موافقة.|PowerShell এই ফোল্ডারের বাইরে চলতে পারে। প্রতি কমান্ডে অনুমতি প্রয়োজন।|PowerShell pode operar fora destas pastas. Cada comando requer aprovação.
Model düşünme aşamasında durdu. Yanıt sınırını artırıp tekrar deneyin.|The model stopped before answering. Increase the response token limit and retry.|模型在思考阶段停止。请提高回复长度限制后重试。|मॉडल उत्तर देने से पहले रुक गया। उत्तर की टोकन सीमा बढ़ाकर फिर प्रयास करें।|El modelo se detuvo antes de responder. Aumenta el límite de tokens y vuelve a intentarlo.|Le modèle s’est arrêté avant de répondre. Augmentez la limite de jetons et réessayez.|توقف النموذج قبل الإجابة. ارفع حد رموز الرد وحاول مجددًا.|উত্তর দেওয়ার আগে মডেল থেমে গেছে। টোকেনের সীমা বাড়িয়ে আবার চেষ্টা করুন।|O modelo parou antes de responder. Aumente o limite de tokens e tente novamente.
Kayıt iki dakika sürdü. Eksik ses gönderilmedi.|Recording reached two minutes. The partial recording was not sent.|录音已达两分钟，未发送不完整的录音。|रिकॉर्डिंग दो मिनट तक चली। अधूरी रिकॉर्डिंग नहीं भेजी गई।|La grabación alcanzó dos minutos. No se envió la grabación parcial.|L’enregistrement a atteint deux minutes. L’audio incomplet n’a pas été envoyé.|بلغ التسجيل دقيقتين. لم يُرسل التسجيل الناقص.|রেকর্ডিং দুই মিনিট হয়েছে। অসম্পূর্ণ রেকর্ডিং পাঠানো হয়নি।|A gravação atingiu dois minutos. O áudio incompleto não foi enviado.
Ses algılandı; gönderiliyor…|Speech recognized. Sending…|已识别语音，正在发送…|आवाज़ पहचानी गई। भेज रहे हैं…|Voz reconocida. Enviando…|Voix reconnue. Envoi…|تم التعرف على الصوت، جارٍ الإرسال…|কথা শনাক্ত হয়েছে, পাঠানো হচ্ছে…|Voz reconhecida. Enviando…
Konuşma algılanmadı veya tanıma başarısız oldu.|No speech detected or recognition failed.|未检测到语音或识别失败。|आवाज़ नहीं मिली या पहचान विफल हुई।|No se detectó voz o falló el reconocimiento.|Aucune voix détectée ou échec de la reconnaissance.|لم يُكتشف كلام أو فشل التعرف عليه.|কথা শোনা যায়নি বা শনাক্ত করা যায়নি।|Nenhuma fala detectada ou falha no reconhecimento.
Ses metne çevrildi; göndermeden önce düzenleyebilirsiniz.|Transcribed. You can edit the text before sending.|语音已转录，可在发送前编辑。|आवाज़ को पाठ में बदल दिया गया। भेजने से पहले संपादित करें।|Audio transcrito. Puedes editarlo antes de enviar.|Transcription prête. Modifiez le texte avant l’envoi si besoin.|تم تحويل الكلام إلى نص. يمكنك تعديله قبل الإرسال.|কথা লেখায় রূপান্তরিত হয়েছে। পাঠানোর আগে পরিবর্তন করতে পারেন।|Áudio transcrito. Você pode editar antes de enviar.
1 istek|1 request|1 条请求|1 अनुरोध|1 solicitud|1 requête|طلب واحد|1 অনুরোধ|1 pedido
Sohbet sabitlendi|Chat pinned|对话已置顶|चैट पिन की गई|Chat fijado|Discussion épinglée|تم تثبيت المحادثة|চ্যাট পিন করা হয়েছে|Conversa fixada
Sohbet sabitlemesi kaldırıldı|Chat unpinned|已取消置顶|चैट अनपिन की गई|Chat desfijado|Discussion détachée|أُلغي تثبيت المحادثة|চ্যাট আনপিন করা হয়েছে|Conversa desafixada
Gizlilik ve yerel veriler|Privacy and local data|隐私和本地数据|गोपनीयता और स्थानीय डेटा|Privacidad y datos locales|Confidentialité et données locales|الخصوصية والبيانات المحلية|গোপনীয়তা ও স্থানীয় ডেটা|Privacidade e dados locais
Sohbetler, hafıza notları, bilgi bankası, planlı görevler ve ayarlar bu cihazdaki SQLite veritabanında saklanır. Kalıcı not sayısı|Chats, notes, knowledge base, tasks and settings are stored in SQLite on this device. Saved notes|对话、笔记、知识库、计划任务和设置保存在此设备上的 SQLite 数据库中。笔记数量|चैट, नोट, ज्ञानकोष, कार्य और सेटिंग इस डिवाइस पर SQLite में रहते हैं। सहेजे गए नोट|Chats, notas, documentos, tareas y ajustes se guardan en SQLite en este dispositivo. Notas|Les discussions, notes, documents, tâches et réglages sont stockés localement dans SQLite. Notes|المحادثات والملاحظات وقاعدة المعرفة والمهام والإعدادات محفوظة محليًا في SQLite. عدد الملاحظات|চ্যাট, নোট, জ্ঞানভান্ডার, কাজ ও সেটিংস এই ডিভাইসের SQLite ডেটাবেসে থাকে। সংরক্ষিত নোট|Conversas, notas, base de conhecimento, tarefas e ajustes ficam no SQLite deste dispositivo. Notas
Silinen veriler geri alınamaz. Önce yerel bir yedek alabilirsiniz.|Deletion is permanent. You can make a local backup first.|删除后无法恢复。建议先在本地备份。|मिटाया गया डेटा वापस नहीं मिलेगा। पहले बैकअप ले सकते हैं।|El borrado es permanente. Puedes crear una copia local antes.|La suppression est définitive. Vous pouvez d’abord créer une copie locale.|الحذف نهائي. يمكنك حفظ نسخة احتياطية محلية أولًا.|মুছে ফেলা ডেটা ফেরানো যাবে না। আগে স্থানীয় ব্যাকআপ নিতে পারেন।|A exclusão é permanente. Você pode fazer um backup local antes.
Sohbet geçmişini sil|Delete chat history|删除对话历史|चैट इतिहास मिटाएँ|Borrar historial|Supprimer l’historique|حذف سجل المحادثات|চ্যাট ইতিহাস মুছুন|Excluir histórico
Hafıza notlarını sil|Delete memory notes|删除记忆笔记|मेमोरी नोट मिटाएँ|Borrar notas de memoria|Supprimer les notes|حذف ملاحظات الذاكرة|মেমোরির নোট মুছুন|Excluir notas da memória
Yerel yedek al|Back up locally|本地备份|स्थानीय बैकअप लें|Copia local|Sauvegarder en local|نسخة احتياطية محلية|স্থানীয় ব্যাকআপ নিন|Backup local
Dosya değişikliklerini incele|Review file changes|检查文件更改|फ़ाइल परिवर्तन देखें|Revisar cambios|Vérifier les modifications|مراجعة تغييرات الملف|ফাইলের পরিবর্তন দেখুন|Revisar alterações
Gözat…|Browse…|浏览…|ब्राउज़ करें…|Examinar…|Parcourir…|تصفح…|ব্রাউজ…|Procurar…
Sistem Tanılama|System diagnostics|系统诊断|सिस्टम जाँच|Diagnóstico del sistema|Diagnostic système|تشخيص النظام|সিস্টেম পরীক্ষা|Diagnóstico do sistema
Kullan|Use|使用|उपयोग करें|Usar|Utiliser|استخدام|ব্যবহার করুন|Usar
Belge ekle|Add document|添加文档|दस्तावेज़ जोड़ें|Añadir documento|Ajouter un document|إضافة مستند|নথি যোগ করুন|Adicionar documento
Klasör içe aktar|Import folder|导入文件夹|फ़ोल्डर आयात करें|Importar carpeta|Importer un dossier|استيراد مجلد|ফোল্ডার আমদানি করুন|Importar pasta
Anlamsal aramayı hazırla|Set up semantic search|配置语义搜索|अर्थ आधारित खोज सेट करें|Preparar búsqueda semántica|Préparer la recherche sémantique|إعداد البحث الدلالي|অর্থভিত্তিক অনুসন্ধান তৈরি করুন|Preparar busca semântica
Seçili belgeyi kaldır|Remove selected document|移除所选文档|चुना दस्तावेज़ हटाएँ|Quitar documento|Retirer le document|إزالة المستند المحدد|নির্বাচিত নথি সরান|Remover documento
Seçili görevi iptal et|Cancel selected task|取消所选任务|चुना कार्य रद्द करें|Cancelar tarea|Annuler la tâche|إلغاء المهمة المحددة|নির্বাচিত কাজ বাতিল করুন|Cancelar tarefa
Filtrele|Filter|筛选|फ़िल्टर|Filtrar|Filtrer|تصفية|ফিল্টার|Filtrar
Önceki|Previous|上一页|पिछला|Anterior|Précédent|السابق|আগের|Anterior
Sonraki|Next|下一页|अगला|Siguiente|Suivant|التالي|পরের|Próximo
CSV olarak dışa aktar…|Export CSV…|导出 CSV…|CSV निर्यात…|Exportar CSV…|Exporter en CSV…|تصدير CSV…|CSV রপ্তানি…|Exportar CSV…
30 günden eskileri sil…|Delete entries older than 30 days…|删除超过 30 天的记录…|30 दिन से पुराने रिकॉर्ड मिटाएँ…|Borrar registros de más de 30 días…|Supprimer les entrées de plus de 30 jours…|حذف السجلات الأقدم من 30 يومًا…|৩০ দিনের পুরোনো তথ্য মুছুন…|Excluir registros com mais de 30 dias…
Aşağıda yapılacak işlem, uygulanma yöntemi ve varsa gönderilecek içerik yer alıyor. Onay vermeden önce ayrıntıları kontrol edin.|Review the action, how it will run and any content to be sent before approving.|批准前请检查操作、执行方式和将发送的内容。|स्वीकृति से पहले कार्रवाई, विधि और भेजी जाने वाली सामग्री जाँचें।|Antes de aprobar, revisa la acción, el método y el contenido que se enviará.|Avant de confirmer, vérifiez l’action, la méthode et le contenu envoyé.|راجع الإجراء وطريقة التنفيذ وأي محتوى سيُرسل قبل الموافقة.|অনুমোদনের আগে কাজ, পদ্ধতি এবং কী পাঠানো হবে দেখে নিন।|Antes de aprovar, confira a ação, o método e o conteúdo que será enviado.
“{title}” sohbeti, özeti ve tüm mesajları kalıcı olarak silinecek.|“{title}”, its summary and all its messages will be permanently deleted.|将永久删除“{title}”、摘要及其中的所有消息。|“{title}”, उसका सारांश और सभी संदेश हमेशा के लिए मिट जाएंगे।|Se borrarán para siempre «{title}», su resumen y todos sus mensajes.|« {title} », son résumé et tous ses messages seront définitivement supprimés.|ستُحذف محادثة «{title}» وملخصها وجميع رسائلها نهائيًا.|“{title}”, এর সারাংশ ও সব বার্তা স্থায়ীভাবে মুছে যাবে।|“{title}”, seu resumo e todas as mensagens serão excluídos permanentemente.
Diğer sohbetler, hafıza notları ve ayarlar korunacak. Etkin sohbeti silerseniz başka bir sohbet açılacak.|Other chats, notes and settings will be kept. Deleting the active chat opens another one.|其他对话、笔记和设置将保留。删除当前对话后将打开另一对话。|अन्य चैट, नोट और सेटिंग रहेंगी। सक्रिय चैट मिटाने पर दूसरी खुलेगी।|Se conservan los demás chats, notas y ajustes. Si borras el chat activo, se abrirá otro.|Les autres discussions, notes et réglages sont conservés. Si vous supprimez la discussion active, une autre s’ouvrira.|تبقى المحادثات الأخرى والملاحظات والإعدادات. ستُفتح محادثة أخرى إذا حذفت الحالية.|অন্য চ্যাট, নোট ও সেটিংস থাকবে। বর্তমান চ্যাট মুছলে অন্যটি খুলবে।|As outras conversas, notas e configurações serão mantidas. Se excluir a conversa ativa, outra será aberta.
Kayıtların silineceği yerel veritabanı|Local database affected|受影响的本地数据库|प्रभावित स्थानीय डेटाबेस|Base de datos local afectada|Base de données locale concernée|قاعدة البيانات المحلية المعنية|স্থানীয় ডেটাবেস|Banco de dados local afetado
Belge eklenemedi|Could not add document|无法添加文档|दस्तावेज़ नहीं जोड़ा जा सका|No se pudo añadir el documento|Impossible d’ajouter le document|تعذرت إضافة المستند|নথি যোগ করা যায়নি|Não foi possível adicionar o documento
Kaydetme engellendi|Saving blocked|保存已阻止|सहेजना अवरुद्ध|Guardado bloqueado|Enregistrement bloqué|تم منع الحفظ|সংরক্ষণ আটকে গেছে|Salvamento bloqueado
Ekran al|Capture screen|截取屏幕|स्क्रीन कैप्चर करें|Capturar pantalla|Capturer l’écran|التقاط الشاشة|স্ক্রিন ক্যাপচার|Capturar tela
Nexus ilk kurulumu|Nexus first-time setup|Nexus 初次设置|Nexus की पहली सेटअप|Configuración inicial de Nexus|Configuration initiale de Nexus|الإعداد الأولي لـ Nexus|Nexus-এর প্রথম সেটআপ|Configuração inicial do Nexus
Zaman|Time|时间|समय|Hora|Heure|الوقت|সময়|Hora
Yedeklemeyi onayla|Confirm backup|确认备份|बैकअप की पुष्टि करें|Confirmar copia de seguridad|Confirmer la sauvegarde|تأكيد النسخ الاحتياطي|ব্যাকআপ নিশ্চিত করুন|Confirmar backup
Dosya bulunamadı.|File not found.|找不到文件。|फ़ाइल नहीं मिली।|Archivo no encontrado.|Fichier introuvable.|لم يتم العثور على الملف.|ফাইল পাওয়া যায়নি।|Arquivo não encontrado.
Sayfa 1 / 1|Page 1 / 1|第 1 / 1 页|पृष्ठ 1 / 1|Página 1 / 1|Page 1 / 1|صفحة 1 / 1|পৃষ্ঠা 1 / 1|Página 1 / 1
Tamam|OK|确定|ठीक है|Aceptar|OK|موافق|ঠিক আছে|OK
Dosya adı:|File name:|文件名：|फ़ाइल का नाम:|Nombre de archivo:|Nom du fichier :|اسم الملف:|ফাইলের নাম:|Nome do arquivo:
Dosya türü:|File type:|文件类型：|फ़ाइल प्रकार:|Tipo de archivo:|Type de fichier :|نوع الملف:|ফাইলের ধরন:|Tipo de arquivo:
Konum:|Location:|位置：|स्थान:|Ubicación:|Emplacement :|الموقع:|অবস্থান:|Local:
Ad|Name|名称|नाम|Nombre|Nom|الاسم|নাম|Nome
Boyut|Size|大小|आकार|Tamaño|Taille|الحجم|আকার|Tamanho
Tür|Type|类型|प्रकार|Tipo|Type|النوع|ধরন|Tipo
Değiştirilme tarihi|Date modified|修改日期|संशोधन की तारीख|Fecha de modificación|Date de modification|تاريخ التعديل|পরিবর্তনের তারিখ|Data de modificação
Yeni klasör|New folder|新文件夹|नया फ़ोल्डर|Nueva carpeta|Nouveau dossier|مجلد جديد|নতুন ফোল্ডার|Nova pasta
Tümünü seç|Select all|全选|सभी चुनें|Seleccionar todo|Tout sélectionner|تحديد الكل|সব নির্বাচন করুন|Selecionar tudo
Yapıştır|Paste|粘贴|चिपकाएँ|Pegar|Coller|لصق|পেস্ট|Colar
Kes|Cut|剪切|काटें|Cortar|Couper|قص|কাটুন|Recortar
Geri al|Undo|撤销|पूर्ववत करें|Deshacer|Annuler|تراجع|পূর্বাবস্থায় ফেরান|Desfazer
Yinele|Redo|重做|फिर से करें|Rehacer|Rétablir|إعادة|আবার করুন|Refazer
Model hatası|Model error|模型错误|मॉडल त्रुटि|Error de modelo|Erreur du modèle|خطأ في النموذج|মডেল ত্রুটি|Erro do modelo"""

_LABELS: dict[str, dict[str, str]] = {}
for _line in _ROWS.splitlines():
    _values = _line.split("|")
    _LABELS[_values[0]] = dict(zip(LANGUAGES, _values, strict=True))


def label(text: str, language: str) -> str:
    if language == "tr":
        return text
    return _LABELS.get(text, {}).get(language, EXTRA_LABELS.get(text, {}).get(language, text))


_ATTACHMENT_LABELS = tuple(value.casefold() + " " for value in _LABELS["Ekler:"].values())


def has_attachment_label(text: str) -> bool:
    """Eski sohbetler farklı bir arayüz diliyle kaydedilmiş olabilir."""
    folded = text.casefold()
    return "ekler:" in folded or folded.rsplit("\n\n", 1)[-1].startswith(_ATTACHMENT_LABELS)


def recurrence_label(value: str, language: str) -> str:
    names = {"hourly": "Saatlik", "daily": "Günlük", "weekly": "Haftalık", "": "Tek seferlik"}
    return label(names[value], language) if value in names else value


@lru_cache(maxsize=1)
def _message_patterns() -> tuple[tuple[re.Pattern[str], str], ...]:
    patterns = []
    for source in EXTRA_LABELS:
        fields = re.split(r"(\{\d+\})", source)
        if len(fields) == 1 or len(fields) > 13 or not re.search(
            r"[A-Za-zçğıöşüÇĞİÖŞÜ]{3}", "".join(fields[::2]),
        ):
            continue
        expression = "".join(
            f"(?P<p{part[1:-1]}>.*?)" if index % 2 else re.escape(part)
            for index, part in enumerate(fields)
        )
        patterns.append((re.compile(expression, re.DOTALL), source))
    return tuple(sorted(patterns, key=lambda item: -len(item[1])))


def message(text: str, language: str) -> str:
    """Translate an application message, leaving interpolated values untouched."""
    if language == "tr" or not text:
        return text
    translated = label(text, language)
    if translated != text:
        return translated
    if len(text) > 12000:
        return text
    for pattern, source in _message_patterns():
        match = pattern.fullmatch(text)
        if match:
            return re.sub(
                r"\{(\d+)\}", lambda field: match.group("p" + field[1]), label(source, language),
            )
    return text


def formatted(source: str, language: str, values: dict[str, str]) -> str:
    """Translate before interpolation, including adjacent fields in approval documents."""
    return re.sub(r"\{(\d+)\}", lambda field: values[field[1]], label(source, language))
