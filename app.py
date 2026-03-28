import streamlit as st
import pandas as pd
import numpy as np
import re
import io

# Configuração da Página
st.set_page_config(page_title="OmniStock - ALLBRVE", page_icon="📦", layout="wide")
st.title("📦 ALLBRVE Hub - Módulo OmniStock")
st.markdown("Balanceamento logístico inteligente entre Matriz, Stand e Loja.")

# 1. SETUP DE GRADE NA TELA (Mínimos e Máximos)
st.header("1️⃣ Setup de Limites (Grade)")
st.markdown("Ajuste os limites da semana. A Matriz é o pulmão do e-commerce (Transbordo).")

# Dados padrão (baseados nas suas linhas de produto)
default_setup = {
    'Subcategoria': ['Top Act', 'Top Act', 'Top Act', 'Top Act', 'Camiseta Tech Light', 'Camiseta Tech Light', 'Camiseta Tech Light', 'Camiseta Tech Light', 'Cropped Oversized', 'Cropped Oversized', 'Cropped Oversized', 'Cropped Oversized'],
    'Tamanho': ['P', 'M', 'G', 'GG', 'P', 'M', 'G', 'GG', 'P', 'M', 'G', 'GG'],
    'Matriz_Min': [4, 4, 3, 2, 3, 6, 6, 3, 5, 5, 2, 1],
    'Matriz_Max': [None, None, None, None, None, None, None, None, None, None, None, None],
    'Stand_Min': [4, 4, 2, 1, 1, 3, 3, 2, 2, 2, 1, 1],
    'Stand_Max': [6, 6, 3, 2, 2, 5, 5, 3, 4, 4, 2, 2],
    'Loja_Min': [2, 2, 2, 1, 1, 3, 3, 1, 2, 2, 1, 1],
    'Loja_Max': [5, 5, 4, 2, 2, 5, 5, 2, 4, 2, 2, 2]
}

# Editor de Tabela no Navegador
df_setup_default = pd.DataFrame(default_setup)
setup_df = st.data_editor(df_setup_default, num_rows="dynamic", use_container_width=True)

# 2. UPLOAD DOS RELATÓRIOS DO BLING
st.header("2️⃣ Importar Saldos do Bling")
col1, col2, col3 = st.columns(3)

with col1:
    st.subheader("🏢 Matriz")
    matriz_file = st.file_uploader("Upload CSV Matriz", type=['csv'])
with col2:
    st.subheader("🎪 Stand Allbrve day")
    stand_file = st.file_uploader("Upload CSV Stand", type=['csv'])
with col3:
    st.subheader("🏪 ALLBRVE STORE")
    loja_file = st.file_uploader("Upload CSV Loja", type=['csv'])

# 3. MOTOR DE PROCESSAMENTO
if st.button("🚀 Executar Balanceamento OmniStock", type="primary", use_container_width=True):
    if matriz_file and stand_file and loja_file:
        with st.spinner("Analisando rotas e travando ping-pongs..."):
            
            # Carregar Arquivos
            try:
                matriz_df = pd.read_csv(matriz_file, sep=';', decimal=',', quotechar='"')
                stand_df = pd.read_csv(stand_file, sep=';', decimal=',', quotechar='"')
                loja_df = pd.read_csv(loja_file, sep=';', decimal=',', quotechar='"')
            except Exception as e:
                st.error("Erro ao ler os arquivos. Certifique-se de que são os CSVs originais do Bling.")
                st.stop()
                
            matriz_df['Deposito'] = 'Matriz'
            stand_df['Deposito'] = 'Stand'
            loja_df['Deposito'] = 'Loja'
            
            df_all = pd.concat([matriz_df, stand_df, loja_df], ignore_index=True)
            df_all['Quantidade'] = pd.to_numeric(df_all['Quantidade'], errors='coerce').fillna(0)
            df_agg = df_all.groupby(['Código', 'Produto', 'Deposito'])['Quantidade'].sum().reset_index()

            # Extratores de Categoria e Tamanho
            def extract_size(produto):
                m = re.search(r'(?i)tamanho:\s*([A-Za-z0-9-]+)', str(produto))
                return m.group(1).upper() if m else None

            df_agg['Tamanho'] = df_agg['Produto'].apply(extract_size)
            
            subcategorias = sorted(setup_df['Subcategoria'].dropna().unique(), key=len, reverse=True)
            
            def extract_subcategory(produto):
                produto_lower = str(produto).lower()
                for subcat in subcategorias:
                    words = subcat.lower().split()
                    if all(re.search(r'\b' + re.escape(w) + r'\b', produto_lower) for w in words):
                        return subcat
                return None

            df_agg['Subcategoria'] = df_agg['Produto'].apply(extract_subcategory)
            
            df_filtered = df_agg[df_agg['Subcategoria'].notnull() & df_agg['Tamanho'].notnull()].copy()
            df_pivot = df_filtered.pivot_table(index=['Código', 'Produto', 'Subcategoria', 'Tamanho'], 
                                               columns='Deposito', values='Quantidade', aggfunc='sum').fillna(0).reset_index()
            for col in ['Matriz', 'Stand', 'Loja']:
                if col not in df_pivot.columns:
                    df_pivot[col] = 0.0

            df_final = pd.merge(df_pivot, setup_df, on=['Subcategoria', 'Tamanho'], how='inner')
            
            transfers = []
            
            # Algoritmo OmniStock (Prioridade + Trava Bidirecional)
            for idx, row in df_final.iterrows():
                M_atual, S_atual, L_atual = row['Matriz'], row['Stand'], row['Loja']
                
                M_min = row['Matriz_Min'] if pd.notnull(row['Matriz_Min']) else 0
                M_max = row['Matriz_Max'] if pd.notnull(row['Matriz_Max']) else np.inf
                S_min = row['Stand_Min'] if pd.notnull(row['Stand_Min']) else 0
                S_max = row['Stand_Max'] if pd.notnull(row['Stand_Max']) else S_min
                L_min = row['Loja_Min'] if pd.notnull(row['Loja_Min']) else 0
                L_max = row['Loja_Max'] if pd.notnull(row['Loja_Max']) else L_min

                has_received = {'Matriz': False, 'Stand': False, 'Loja': False}
                
                # Nível 1: Matriz
                if M_atual < M_min:
                    M_req = M_max - M_atual
                    if M_req > 0 and S_atual > 0:
                        amount = min(M_req, S_atual)
                        M_atual += amount
                        S_atual -= amount
                        M_req -= amount
                        has_received['Matriz'] = True
                        transfers.append({'Rota': 'Stand -> Matriz', 'Código': row['Código'], 'Produto': row['Produto'], 'Quantidade': amount})
                        
                    if M_req > 0 and L_atual > 0:
                        amount = min(M_req, L_atual)
                        M_atual += amount
                        L_atual -= amount
                        M_req -= amount
                        has_received['Matriz'] = True
                        transfers.append({'Rota': 'Loja -> Matriz', 'Código': row['Código'], 'Produto': row['Produto'], 'Quantidade': amount})

                # Nível 2: Stand
                if S_atual < S_min:
                    S_req = S_max - S_atual
                    if S_req > 0 and L_atual > 0:
                        amount = min(S_req, L_atual)
                        S_atual += amount
                        L_atual -= amount
                        S_req -= amount
                        has_received['Stand'] = True
                        transfers.append({'Rota': 'Loja -> Stand', 'Código': row['Código'], 'Produto': row['Produto'], 'Quantidade': amount})
                        
                    M_excess = max(0, M_atual - M_min)
                    if S_req > 0 and M_excess > 0 and not has_received['Matriz']: # Trava Anti-PingPong
                        amount = min(S_req, M_excess)
                        S_atual += amount
                        M_atual -= amount
                        S_req -= amount
                        has_received['Stand'] = True
                        transfers.append({'Rota': 'Matriz -> Stand', 'Código': row['Código'], 'Produto': row['Produto'], 'Quantidade': amount})

                # Nível 3: Loja
                if L_atual < L_min:
                    L_req = L_max - L_atual
                    M_excess = max(0, M_atual - M_min)
                    if L_req > 0 and M_excess > 0 and not has_received['Matriz']:
                        amount = min(L_req, M_excess)
                        L_atual += amount
                        M_atual -= amount
                        L_req -= amount
                        has_received['Loja'] = True
                        transfers.append({'Rota': 'Matriz -> Loja', 'Código': row['Código'], 'Produto': row['Produto'], 'Quantidade': amount})
                        
                    S_excess = max(0, S_atual - S_min)
                    if L_req > 0 and S_excess > 0 and not has_received['Stand']:
                        amount = min(L_req, S_excess)
                        L_atual += amount
                        S_atual -= amount
                        L_req -= amount
                        has_received['Loja'] = True
                        transfers.append({'Rota': 'Stand -> Loja', 'Código': row['Código'], 'Produto': row['Produto'], 'Quantidade': amount})

            # GERADOR DE EXCEL (PDF/Romaneio)
            if transfers:
                df_transfers = pd.DataFrame(transfers).sort_values(by=['Rota', 'Produto'])
                
                output = io.BytesIO()
                writer = pd.ExcelWriter(output, engine='xlsxwriter')
                workbook = writer.book
                worksheet = workbook.add_worksheet('Romaneio')
                
                header_format = workbook.add_format({'bold': True, 'bg_color': '#111827', 'font_color': 'white', 'border': 1, 'align': 'center'})
                route_format = workbook.add_format({'bold': True, 'bg_color': '#e5e7eb', 'border': 1, 'align': 'left'})
                cell_format = workbook.add_format({'border': 1, 'align': 'left', 'text_wrap': True})
                num_format = workbook.add_format({'border': 1, 'align': 'center', 'bold': True})
                check_format = workbook.add_format({'border': 1, 'align': 'center', 'font_color': '#9ca3af'})
                
                worksheet.set_column('A:A', 22)
                worksheet.set_column('B:B', 65)
                worksheet.set_column('C:C', 15)
                worksheet.set_column('D:D', 15)
                
                worksheet.write(0, 0, 'ROTA / SENTIDO', header_format)
                worksheet.write(0, 1, 'PRODUTO / TAMANHO', header_format)
                worksheet.write(0, 2, 'QTD SEPARAR', header_format)
                worksheet.write(0, 3, 'CONFERIDO', header_format)
                
                row_idx = 1
                current_route = ""
                for _, row_data in df_transfers.iterrows():
                    if row_data['Rota'] != current_route:
                        current_route = row_data['Rota']
                        worksheet.merge_range(row_idx, 0, row_idx, 3, f"📦 ROTA: {current_route.upper()}", route_format)
                        row_idx += 1
                        
                    worksheet.write(row_idx, 0, row_data['Rota'], cell_format)
                    worksheet.write(row_idx, 1, row_data['Produto'], cell_format)
                    worksheet.write(row_idx, 2, row_data['Quantidade'], num_format)
                    worksheet.write(row_idx, 3, '[   ]', check_format)
                    worksheet.set_row(row_idx, 25)
                    row_idx += 1
                    
                writer.close()
                excel_data = output.getvalue()
                
                st.success(f"✅ Balanceamento concluído! {len(df_transfers)} movimentações geradas.")
                
                st.download_button(
                    label="🖨️ Baixar Romaneio de Expedição (Excel)",
                    data=excel_data,
                    file_name="Romaneio_OmniStock_ALLBRVE.xlsx",
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    type="primary"
                )
                
                st.subheader("📊 Resumo de Movimentações")
                summary = df_transfers.groupby('Rota')['Quantidade'].sum().reset_index()
                st.dataframe(summary, use_container_width=True)
                
            else:
                st.info("Nenhuma transferência necessária. Estoque já está balanceado!")
    else:
        st.warning("⚠️ Faça o upload dos 3 arquivos CSV do Bling para executar.")
